"""Line-framed stdio MCP allow-list bridge; never widens the original bundle."""
import argparse
import os
import json
import subprocess
import sys
import threading


def main():
    # DSH and MCP both speak UTF-8 even with Windows legacy pipe defaults.
    sys.stdin.reconfigure(encoding='utf-8', errors='strict')
    sys.stdout.reconfigure(encoding='utf-8', errors='strict', newline='\n')
    parser = argparse.ArgumentParser()
    parser.add_argument('--allowed', required=True)
    parser.add_argument('command', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    allowed = set(json.loads(args.allowed))
    command = args.command[1:] if args.command[:1] == ['--'] else args.command
    child = subprocess.Popen(command, env=dict(os.environ, PYTHONIOENCODING="utf-8"), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=sys.stderr, text=True, encoding='utf8', bufsize=1)
    lock = threading.Lock()
    def emit(value):
        with lock:
            sys.stdout.write(json.dumps(value, ensure_ascii=False) + '\n')
            sys.stdout.flush()
    def replies():
        for line in child.stdout:
            value = json.loads(line)
            result = value.get('result')
            if isinstance(result, dict) and isinstance(result.get('tools'), list):
                result['tools'] = [tool for tool in result['tools'] if tool.get('name') in allowed]
            emit(value)
    reader = threading.Thread(target=replies, daemon=True)
    reader.start()
    try:
        for line in sys.stdin:
            value = json.loads(line)
            if value.get('method') == 'tools/call' and value.get('params', {}).get('name') not in allowed:
                emit({'jsonrpc':'2.0', 'id':value.get('id'), 'error':{'code':-32601, 'message':'Tool is not in the configured allow-list'}})
                continue
            child.stdin.write(line)
            child.stdin.flush()
    finally:
        child.stdin.close()
        try:
            child.wait(timeout=3)
        except subprocess.TimeoutExpired:
            child.terminate()
        reader.join(3)


if __name__ == '__main__':
    main()
