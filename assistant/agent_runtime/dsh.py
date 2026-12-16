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
import time
from .contracts import RunResult
from .windows_job import WindowsJob, CREATE_SUSPENDED
from .codex import CodexAdapter


def chat_model(request):
    """Only standalone, read-only channel requests qualify for a cheaper turn."""
    if (request.model != 'gpt-6.3-astra' or request.config.get('dsh_goal')
            or request.images or request.context_only or request.output_schema
            or not {'personal', 'guance'}.issubset(request.config.get('tool_servers') or {})):
        return request.model
    header, sep, body = request.prompt.partition('\n用户消息：\n')
    if not sep or not header.startswith(('当前回复渠道：qq。', '当前回复渠道：weixin。')):
        return request.model
    text = body.strip().rstrip('。！？!?~～')
    if re.fullmatch(
        r'你好|在吗|早安|早上好|晚上好|晚安|谢谢你?|辛苦了|还没提醒吗|今天发过提醒吗|盯盘开了吗|'
        r'(?:帮我)?(?:查一下|查下|看看|查看)?(?:今天|今日|本月)?'
        r'(?:用量|预算余额|自选列表|盯盘状态|研判剩余额度|模型开销)(?:是多少|还有多少)?|'
        r'(?:帮我)?(?:查一下|查下|看看)?(?:\d{6}|[\u4e00-\u9fff]{1,10}ETF)'
        r'(?:现在|最新)?(?:价格|报价|现价|涨跌幅|多少钱)(?:是多少|多少)?', text, re.I):
        return 'gpt-6-luna'
    return request.model


class DshAdapter:
    capabilities = {'provider': 'dsh', 'resume': True, 'interrupt': True,
                    'streaming': True, 'steer': False, 'images': False,
                    'subagents': True, 'interactive_approvals': False,
                    'append_context': False, 'native_tool_loop': True,
                    'goal_continuation': 'native_dsh_goal_round_driver', 'goal_run_limits': True,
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
            {'id': 'agent-default-model', 'config': {'provider': 'runtoken', 'model': chat_model(request)}},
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
        if (request.native_session_id and not request.config.get('dsh_goal')
                and 'personal' in (request.config.get('tool_servers') or {})
                and 'guance' in request.config['tool_servers']):
            patches.append({'id':'guance-chat-history', 'name':str(Path(__file__).with_name('dsh_chat_history.mjs')),
                            'config':{'sessionId':request.native_session_id}})
        return [entry for entry in patches if not entry.get('name')] + ([{'insert': [entry for entry in patches if entry.get('name')]}] if any(entry.get('name') for entry in patches) else [])

    def run(self, request, on_event, cancel_event):
        native = request.native_session_id
        final = ''
        usage = {}
        child = owner = None
        overlay = stop_path = None
        plan=request.config.get('dsh_goal')
        goal_result=None
        try:
            if cancel_event.is_set():
                return RunResult(native, '', 'cancelled')
            if not self.executable:
                raise ValueError('Installed DSH launcher not found')
            patches = self.overlay(request)
            if patches[0]['config']['model'] != request.model:
                usage['routed_model'] = patches[0]['config']['model']
            if plan:
                if request.output_schema or request.images:
                    raise ValueError('DSH Goal expects a text request without an output schema')
                stop_file=tempfile.NamedTemporaryFile(suffix='.dsh-stop',delete=False)
                stop_path=Path(stop_file.name)
                stop_file.close()
                stop_path.unlink()
                driver=Path(__file__).with_name('dsh_goal_driver.mjs')
                module=Path(os.environ['LOCALAPPDATA'])/'Programs/DSH Desktop/resources/app/node_modules/@deepseek-ai/dsh-agent/lib/index.js'
                options={'objective':plan['identity']['objective'],'nativeGoalId':plan['identity'].get('nativeGoalId'),
                         'remaining':plan['remaining'],'agentModule':str(module),'stopPath':str(stop_path)}
                patches.extend([{'id':'headless-runner','disabled':True},{'insert':[{
                    'id':'guance-dsh-goal','name':str(driver),'config':options}]}])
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
                    prompt = '-' if plan else request.prompt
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
            started=time.monotonic()
            stop_at=None
            while closed < 2 or child.poll() is None or not messages.empty():
                if plan:
                    now=time.monotonic()
                    if cancel_event.is_set() and stop_at is None:
                        stop_path.touch()
                        stop_at=now
                    if (stop_at is not None and now-stop_at>15) or now-started>plan['remaining']['max_seconds']+35:
                        CodexAdapter._stop(child)
                        break
                elif cancel_event.is_set():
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
                elif plan and kind in ('goal_view','goal_result'):
                    view=event['goal']
                    on_event({'type':'goal','provider':'dsh','goal':{
                        **plan['identity'],'status':view['phase'],'nativeGoalId':view['id'],
                        'roundsStarted':view['roundsStarted']}})
                    if kind=='goal_result':
                        goal_result=event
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
            if plan:
                return self.goal_outcome(native,plan,goal_result,tail,cancel_event)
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
            if stop_path:stop_path.unlink(missing_ok=True)
            if overlay:
                Path(overlay).unlink(missing_ok=True)


    @staticmethod
    def goal_outcome(native,plan,result,tail,cancel):
        from .goal_budget import limit_text
        if result is None:
            return RunResult(native,'DSH 目标没有留下完整的运行回执。已保存原任务，未确认的用量需要核对。',
                             'yielded','DSH Goal receipt missing: '+str(tail[-1:])[:500],
                             {'run':{'turns':None,'elapsed_seconds':None,'usage_units':None}})
        usage=result['usage']
        final=result.get('text','').strip()
        status=result['goal']['phase']
        halt=result.get('halt')
        total={key:(plan['used'][key]+usage[key]) if usage.get(key) is not None else plan['used'][key]
               for key in ('turns','elapsed_seconds','usage_units')}
        if status=='complete' and final and result.get('reason')=='completed' and not halt and usage['usage_units'] is not None:
            return RunResult(native,final,'completed',usage={'run':usage})
        if cancel.is_set() or halt=='owner-stop':
            body='目标已停止，工作记录和累计用量已保留。'
        elif usage['usage_units'] is None or halt=='usage-unknown':
            body=limit_text({'used':total,'limits':plan['limits'],'unknown':True})
        elif halt in ('usage-limit','time-limit') or (result['goal'].get('blockedReason') or {}).get('code')=='round-limit':
            body=limit_text({'used':total,'limits':plan['limits'],'unknown':False})
        else:
            blocker=(result['goal'].get('blockedReason') or {}).get('message','本次运行结束时目标仍未确认完成。')
            body='目标尚未完成。'+blocker
        if final:body+='\n\n已保留的阶段结果：\n'+final
        return RunResult(native,body,'yielded',usage={'run':usage})
