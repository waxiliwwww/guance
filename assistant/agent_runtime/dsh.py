"""Native DSH headless harness: durable exact sessions and DSH-owned tool loop.

Credentials remain in the installed DSH profile. Portable MCP configuration and
current private context are mapped into a per-run overlay, never command argv.
"""
import json
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import tempfile
import threading
from .contracts import RunResult
from .windows_job import WindowsJob, CREATE_SUSPENDED
from .codex import CodexAdapter


class DshAdapter:
    capabilities = {'provider': 'dsh', 'resume': True, 'interrupt': True,
                    'streaming': True, 'steer': False, 'images': False,
                    'subagents': True, 'interactive_approvals': False,
                    'append_context': False, 'native_tool_loop': True,
                    'owner_exit_cleanup': 'windows_job_kill_on_close'}

    def __init__(self, executable=None, profile='guance-headless'):
        found = executable or shutil.which('dsh')
        if not found:
            root = Path(os.environ.get('APPDATA', '')) / 'DSH Desktop/host-commands/desktop/generations'
            candidates = sorted(root.glob('*/bin/dsh.cmd'), key=lambda p: p.stat().st_mtime, reverse=True)
            found = candidates[0] if candidates else None
        self.executable = str(found or '')
        self.profile = profile

    def overlay(self, request):
        if request.context_only:
            raise ValueError('DSH headless does not implement silent context append')
        if request.images:
            raise ValueError('DSH headless image input is not mapped; refusing text-only downgrade')
        if not Path(request.cwd).is_dir():
            raise ValueError('Working directory does not exist')
        if request.native_session_id and not re.fullmatch(r'session-[0-9a-f-]{36}', request.native_session_id):
            raise ValueError('Invalid exact DSH session ID')
        options = request.config.get('provider_options') or {}
        base = options.get('model_instructions_file')
        instructions = (Path(base).read_text(encoding='utf-8-sig') if base else '')
        instructions += '\n\n' + request.config.get('instructions', '')
        patches = [
            {'id': 'agent-default-model', 'config': {'provider': 'runtoken', 'model': request.model}},
            {'id': 'system-prompt', 'config': {'personaPrefix': instructions}},
            {'id': 'session-title-llm', 'disabled': True},
        ]
        # DSH owns approvals and execution. Do not prompt an unattended channel.
        patches += [{'id': 'sandbox-policy', 'config': {'mode': 'workspace-write', 'workspaceRoot': str(request.cwd)}},
                    {'id': 'approval', 'config': {'mode': 'never'}}]
        for name, server in (request.config.get('tool_servers') or {}).items():
            if not re.fullmatch(r'[A-Za-z0-9_-]+', name):
                raise ValueError('Invalid MCP server name')
            command = server['command']
            args = server.get('args', [])
            if server.get('allowed_tools'):
                import sys
                command = sys.executable
                args = [str(Path(__file__).resolve().parents[1] / 'dsh_mcp_filter.py'),
                        '--allowed', json.dumps(server['allowed_tools']), '--',
                        server['command'], *args]
            mcp_module = Path(os.environ['LOCALAPPDATA']) / 'Programs/DSH Desktop/resources/app/node_modules/@deepseek-ai/dsh-mcp-client/lib/index.js'
            patches.append({'id': 'guance-mcp-' + name, 'name': str(mcp_module), 'config': {
                'transport': 'stdio', 'serverName': name, 'command': command,
                'args': args, 'env': server.get('env', {}),
                'cwd': str(request.cwd), 'failOnStartupError': True}})
        return [entry for entry in patches if not entry.get('name')] + ([{'insert': [entry for entry in patches if entry.get('name')]}] if any(entry.get('name') for entry in patches) else [])

    def run(self, request, on_event, cancel_event):
        native = request.native_session_id
        final = ''
        usage = {}
        child = owner = None
        overlay = None
        try:
            if cancel_event.is_set():
                return RunResult(native, '', 'cancelled')
            if not self.executable:
                raise ValueError('Installed DSH launcher not found')
            patches = self.overlay(request)
            with tempfile.NamedTemporaryFile(mode='w', suffix='.json', encoding='utf8', delete=False) as f:
                json.dump(patches, f, ensure_ascii=False)
                overlay = f.name
            command = [self.executable, '--profile', self.profile, '--patch', overlay, '--json']
            if native:
                command += ['--session-id', native]
            command += ['-']
            env = dict(os.environ)
            # Do not inherit the delegating desktop session/agent identity.
            for key in list(env):
                if key.startswith('DSH_') and key not in {'DSH_HOME'}:
                    del env[key]
            if os.name == 'nt':
                owner = WindowsJob()
            child = subprocess.Popen(command, cwd=request.cwd, env=env,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding='utf8', errors='replace', bufsize=1,
                creationflags=(subprocess.CREATE_NO_WINDOW | CREATE_SUSPENDED) if os.name == 'nt' else 0,
                start_new_session=os.name != 'nt')
            if owner:
                owner.assign_and_resume(child)
            messages = queue.Queue()
            def read(stream, source):
                try:
                    for line in stream:
                        messages.put((source, line))
                finally:
                    stream.close()
                    messages.put(('closed', source))
            for stream, source in [(child.stdout, 'stdout'), (child.stderr, 'stderr')]:
                threading.Thread(target=read, args=(stream, source), daemon=True).start()
            def write():
                try:
                    prompt = request.prompt
                    if request.output_schema:
                        prompt += '\nReturn only JSON matching this output schema:\n' + Path(request.output_schema).read_text(encoding='utf8')
                    child.stdin.write(prompt)
                    child.stdin.close()
                except (BrokenPipeError, OSError, ValueError):
                    pass
            threading.Thread(target=write, daemon=True).start()
            closed = 0
            tail = []
            reason = None
            got_final = False
            while closed < 2 or child.poll() is None or not messages.empty():
                if cancel_event.is_set():
                    CodexAdapter._stop(child)
                    return RunResult(native, final, 'cancelled', '\n'.join(tail), usage=usage)
                try:
                    source, line = messages.get(timeout=.1)
                except queue.Empty:
                    continue
                if source == 'closed':
                    closed += 1
                    continue
                if source == 'stderr':
                    tail = (tail + [line.strip()])[-8:]
                    continue
                try:
                    event = json.loads(line)
                except ValueError:
                    tail = (tail + [line.strip()])[-8:]
                    continue
                kind = event.get('type')
                if kind == 'session':
                    found = event['sessionId']
                    if native and native != found:
                        raise ValueError('DSH resumed a different session')
                    native = found
                    on_event({'type': 'session', 'provider': 'dsh', 'native_session_id': native})
                elif kind == 'final':
                    final = event.get('text', '')
                    got_final = True
                elif kind == 'status':
                    if event.get('phase') == 'turn_end':
                        reason = event.get('reason')
                    for key, value in event.get('usage', {}).items():
                        if isinstance(value, (int, float)):
                            usage[key] = usage.get(key, 0) + value
                on_event({'type': 'native_event', 'provider': 'dsh', 'native_session_id': native, 'event': event})
            code = child.wait()
            if code or not got_final or (reason or {}).get('kind') != 'completed':
                return RunResult(native, final, 'failed', 'DSH native run failed: ' + json.dumps(reason or tail, ensure_ascii=False), usage)
            if request.output_schema:
                import jsonschema
                jsonschema.validate(json.loads(final), json.loads(Path(request.output_schema).read_text(encoding='utf8')))
            return RunResult(native, final, 'completed', usage=usage)
        except Exception as exc:
            if child:
                CodexAdapter._stop(child)
            return RunResult(native, final, 'failed', str(exc), usage)
        finally:
            if owner:
                owner.close()
            if overlay:
                Path(overlay).unlink(missing_ok=True)
