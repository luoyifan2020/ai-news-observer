"""Portable entry script, loaded by the Windows executable in isolated mode."""

from pathlib import Path
import sys


def main():
    application = Path(__file__).resolve().parent
    sys.path.insert(0, str(application))
    import app

    folder = application.parent / 'data'
    demo = '--demo' in sys.argv
    defaults = ['--skip-import', '--db', str(folder / ('demo.sqlite3' if demo else 'news.sqlite3'))]
    if demo:
        defaults += ['--port', '8766']
    if '--no-browser' in sys.argv:
        sys.argv.remove('--no-browser')
    else:
        defaults.append('--open-browser')
    if not any(x in sys.argv for x in ('collect', 'report', 'import', '-h', '--help')):
        print('AI 资讯观察室  |  ' + ('离线示例' if demo else '个人订阅'), flush=True)
        print('请保留此窗口运行。浏览器未自动打开时，复制下方地址访问。按 Ctrl+C 退出。', flush=True)
    sys.argv[1:1] = defaults  # explicit options supplied by the user take priority
    return app.main()


if __name__ == '__main__':
    sys.exit(main())
