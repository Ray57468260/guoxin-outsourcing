#!/usr/bin/env python
import os
import sys


def main():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "guoxin_plat.settings")
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError("Django 未安装，请先运行项目根目录下的 ./setup.sh。") from exc
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
