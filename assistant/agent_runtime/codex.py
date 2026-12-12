"""Native Codex JSONL adapter, without a model/tool loop or history replay.

Verified against codex-cli 0.173.0-alpha.4.1. Native exec owns persistent history,
tools, approvals and subagents. The caller owns sessions, jobs and event storage.
"""
import json
import os
from pathlib import Path
import queue
import re
import shutil
import signal
import subprocess
import threading
from typing import Any
from uuid import UUID

from .contracts import EventHandler, RunRequest, RunResult
from .windows_job import WindowsJob, CREATE_SUSPENDED


class CodexAdapter:
    capabilities = {
        'provider': 'codex', 'resume': True, 'interrupt': True,
        'interrupt_mode': 'native_process_tree_termination',
        'owner_exit_cleanup': 'windows_job_kill_on_close' if os.name == 'nt' else 'not_guaranteed_on_parent_sigkill',
        'streaming': True, 'interactive_approvals': False,
        'images': True, 'steer': False,
        'subagents': True,
        'subagents_status': 'native_spawn_and_wait_verified; event_detail_depends_on_native_jsonl',
    }

    def __init__(self, executable: str | Path | None = None):
        self.executable = str(executable) if executable else shutil.which('codex')

    @staticmethod
    def native_config(config: dict[str, Any]) -> dict[str, Any]:
        """Translate portable tool configuration at the provider boundary."""
        unknown = set(config) - {'tool_servers', 'web_search', 'provider_options', 'instructions', 'skills', 'continue_goals','goal_run_limits','archive_on_completion'}
        if unknown:
            raise ValueError('Unknown portable runtime configuration: ' + ', '.join(sorted(unknown)))
        if 'archive_on_completion' in config and type(config['archive_on_completion']) is not bool:raise ValueError('archive_on_completion must be boolean')
        options = dict(config.get('provider_options') or {})
        profile=options.pop('permission_profile',None)
        if profile is not None and (not isinstance(profile,str) or not re.fullmatch(r'[a-z][a-z0-9_-]{0,63}',profile)):
            raise ValueError('permission_profile must name an explicitly configured permissions profile')
        if 'goal_run_limits' in config:
            from .run_limits import validate
            validate(config['goal_run_limits'])
        if 'continue_goals' in config and type(config['continue_goals']) is not bool:
            raise ValueError('continue_goals must be boolean')
        if 'instructions' in config:
            if not isinstance(config['instructions'],str):raise ValueError('instructions must be text')
            # Private profile content travels over stdin/RPC, never process argv.
        for name, server in (config.get('tool_servers') or {}).items():
            if not re.fullmatch(r'[A-Za-z0-9_-]+', name):
                raise ValueError('Invalid tool server name')
            prefix = 'mcp_servers.' + name + '.'
            options[prefix + 'command'] = server['command']
            options[prefix + 'args'] = server.get('args', [])
            if 'allowed_tools' in server:
                options[prefix + 'enabled_tools'] = server['allowed_tools']
            if server.get('approval') == 'preauthorized':
                options[prefix + 'default_tools_approval_mode'] = 'approve'
            elif server.get('approval') is not None:
                raise ValueError('Unsupported tool approval mode')
        if 'web_search' in config:
            if not isinstance(config['web_search'], bool):
                raise ValueError('web_search must be a boolean')
            options['web_search'] = 'live' if config['web_search'] else 'disabled'
        return options

    def command(self, request: RunRequest) -> list[str]:
        if (request.config.get('provider_options') or {}).get('permission_profile'):raise ValueError('Named permission profiles require the app-server adapter')
        if request.context_only:raise ValueError('Silent context updates require a harness with append_context support')
        if request.config.get('goal_run_limits'):raise ValueError('Goal run limits require the app-server adapter')
        if request.config.get('continue_goals'):
            raise ValueError('Native goal continuation requires the app-server adapter; CLI does not implement it')
        if not self.executable:
            raise ValueError('Native Codex executable not found')
        if not Path(request.cwd).is_dir():
            raise ValueError('Working directory does not exist')
        if not request.model.strip():
            raise ValueError('Model is required')
        if request.native_session_id:
            # Native CLI also accepts names/--last; this adapter deliberately
            # resumes only the exact UUID persisted for this provider/session.
            UUID(request.native_session_id)
        args = [self.executable, 'exec', '--json', '--skip-git-repo-check',
                '--sandbox', 'workspace-write', '--model', request.model]
        for key, value in self.native_config(request.config).items():
            if key == 'sandbox_mode' and value != 'workspace-write':
                raise ValueError('This adapter uses the workspace-write sandbox')
            args += ['-c', key + '=' + json.dumps(value, ensure_ascii=False)]
        if request.output_schema is not None:
            schema = Path(request.output_schema)
            if not schema.is_absolute():
                schema = Path(request.cwd) / schema
            schema = schema.resolve()
            if not schema.is_file():
                raise ValueError('Output schema file does not exist')
            args += ['--output-schema', str(schema)]
        for image in request.images:
            path = Path(image).resolve()
            if not path.is_file():
                raise ValueError('Input image file does not exist')
            args += ['--image', str(path)]
        if request.native_session_id:
            args += ['resume', request.native_session_id]
        # stdin keeps user content out of OS process listings and command limits.
        return args + ['-']

    @staticmethod
    def _stop(child: subprocess.Popen) -> None:
        if child.poll() is not None:
            return
        if os.name == 'nt':
            subprocess.run(['taskkill', '/PID', str(child.pid), '/T', '/F'],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            try:
                os.killpg(child.pid, signal.SIGTERM)
            except ProcessLookupError:
                return
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            if os.name != 'nt':
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            else:
                child.kill()
            child.wait(timeout=5)

    def run(self, request: RunRequest, on_event: EventHandler,
            cancel_event: threading.Event) -> RunResult:
        native_id = request.native_session_id
        final_text = ''
        usage: dict[str, Any] = {}
        if cancel_event.is_set():
            return RunResult(native_id, '', 'cancelled', 'Cancelled before start')
        try:
            args = self.command(request)
        except (ValueError, TypeError) as error:
            return RunResult(native_id, '', 'failed', str(error))
        env = {k: v for k, v in os.environ.items()
               if not k.startswith('CODEX_') or k == 'CODEX_HOME'}
        # Keep the selected interpreter/tool environment available; auth stays in
        # native CODEX_HOME and is never loaded/copied by this adapter.
        child = None
        owner_job = None
        try:
            if os.name == 'nt':
                owner_job = WindowsJob()
            child = subprocess.Popen(
                args, cwd=request.cwd, env=env, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                encoding='utf8', errors='replace', bufsize=1,
                creationflags=(subprocess.CREATE_NO_WINDOW | CREATE_SUSPENDED) if os.name == 'nt' else 0,
                start_new_session=os.name != 'nt')
            if owner_job is not None:
                owner_job.assign_and_resume(child)
            events: queue.Queue = queue.Queue()

            def read(stream, source):
                try:
                    for line in stream:
                        events.put((source, line.rstrip('\r\n')))
                finally:
                    stream.close()
                    events.put(('closed', source))

            def write():
                try:
                    child.stdin.write((request.config.get('instructions','')+'\n\n' if request.config.get('instructions') else '')+request.prompt)
                    child.stdin.close()
                except (BrokenPipeError, OSError, ValueError):
                    pass

            for stream, name in ((child.stdout, 'stdout'), (child.stderr, 'stderr')):
                threading.Thread(target=read, args=(stream, name), daemon=True).start()
            threading.Thread(target=write, daemon=True).start()
            closed = 0
            completed = False
            failed = None
            stderr_tail: list[str] = []

            def emit(kind, **extra):
                on_event(dict(type=kind, provider='codex',
                              native_session_id=native_id, **extra))

            while closed < 2 or child.poll() is None or not events.empty():
                if cancel_event.is_set():
                    self._stop(child)
                    emit('cancelled', text='Native process tree cancelled')
                    return RunResult(native_id, final_text, 'cancelled', None, usage)
                try:
                    source, line = events.get(timeout=.1)
                except queue.Empty:
                    continue
                if source == 'closed':
                    closed += 1
                    continue
                if source == 'stderr':
                    # Native diagnostics can contain local paths; callers store
                    # this event stream privately, never as public logging.
                    stderr_tail.append(line)
                    stderr_tail = stderr_tail[-20:]
                    emit('progress', native_type='stderr', text=line)
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    if line:
                        emit('progress', native_type='non_json_stdout', text=line)
                    continue
                if not isinstance(event, dict):
                    continue
                kind = event.get('type', 'unknown')
                if kind == 'thread.started':
                    reported = event.get('thread_id')
                    if not reported:
                        failed = 'Native thread.started omitted thread_id'
                        self._stop(child)
                        break
                    if native_id and native_id != reported:
                        failed = 'Native resume returned a different session; no replay attempted'
                        self._stop(child)
                        break
                    native_id = reported
                    # Synchronous callback lets the store persist the ID before
                    # consuming any next event or accepting a later resume.
                    emit('session', native_type=kind, data=event)
                elif kind == 'turn.completed':
                    completed = True
                    usage = event.get('usage') or {}
                    emit('usage', native_type=kind, data=event, usage=usage)
                elif kind in ('turn.failed', 'error'):
                    detail = event.get('error') or event.get('message') or event
                    error_text = detail if isinstance(detail, str) else json.dumps(detail, ensure_ascii=False)
                    if kind == 'turn.failed':
                        failed = error_text
                    emit('error', native_type=kind, text=error_text, data=event)
                else:
                    item = event.get('item') or {}
                    if kind == 'item.completed' and item.get('type') == 'agent_message':
                        final_text = item.get('text', '')
                        emit('message', native_type=kind, text=final_text, data=event)
                    else:
                        emit('progress', native_type=kind, data=event)
            code = child.wait()
            if code or failed or not completed:
                error = failed or '\n'.join(stderr_tail).strip() or 'Native stream ended without turn.completed'
                return RunResult(native_id, final_text, 'failed', error[-4000:], usage)
            return RunResult(native_id, final_text, 'completed', None, usage)
        except Exception as error:
            if child is not None:
                self._stop(child)
            return RunResult(native_id, final_text, 'failed',
                             type(error).__name__ + ': ' + str(error), usage)
        finally:
            if owner_job is not None:
                owner_job.close()
            if child is not None and child.poll() is not None:
                for stream in (child.stdin, child.stdout, child.stderr):
                    if stream is not None:
                        stream.close()
