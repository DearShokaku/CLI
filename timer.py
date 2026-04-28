#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
工作时长统计命令行工具
"""

import argparse
import csv
import datetime
import os
import sys
import time
import uuid
import platform

# 配置文件和数据文件路径
CONFIG_DIR = os.path.join(os.path.expanduser("~"), ".timer")
DATA_FILE = os.path.join(CONFIG_DIR, "records.csv")
STATUS_FILE = os.path.join(CONFIG_DIR, "status.txt")
DATA_LOCK_FILE = os.path.join(CONFIG_DIR, "records.lock")
STATUS_LOCK_FILE = os.path.join(CONFIG_DIR, "status.lock")

# CSV文件的列名
CSV_FIELDNAMES = ["id", "project", "start_time", "end_time", "duration", "date"]

# 锁相关配置
LOCK_TIMEOUT = 10  # 锁超时时间（秒）
LOCK_RETRY_INTERVAL = 0.1  # 重试间隔（秒）


def ensure_config_dir():
    """确保配置目录存在"""
    if not os.path.exists(CONFIG_DIR):
        os.makedirs(CONFIG_DIR)


def acquire_lock(lock_file, timeout=LOCK_TIMEOUT):
    """获取文件锁"""
    ensure_config_dir()
    start_time = time.time()
    
    while time.time() - start_time < timeout:
        try:
            # 尝试创建锁文件（独占创建，文件已存在则失败）
            with open(lock_file, 'x', encoding='utf-8') as f:
                f.write(f"{os.getpid()}|{time.time()}")
            return True
        except FileExistsError:
            # 检查锁是否超时
            try:
                with open(lock_file, 'r', encoding='utf-8') as f:
                    content = f.read().strip()
                    if content:
                        parts = content.split('|')
                        if len(parts) >= 2:
                            lock_time = float(parts[1])
                            # 如果锁已存在超过超时时间的2倍，认为是死锁，强制获取
                            if time.time() - lock_time > timeout * 2:
                                os.remove(lock_file)
                                continue
            except (FileNotFoundError, ValueError, IndexError):
                pass
            
            time.sleep(LOCK_RETRY_INTERVAL)
    
    return False


def release_lock(lock_file):
    """释放文件锁"""
    try:
        if os.path.exists(lock_file):
            os.remove(lock_file)
        return True
    except Exception:
        return False


class FileLock:
    """文件锁上下文管理器"""
    
    def __init__(self, lock_file, timeout=LOCK_TIMEOUT):
        self.lock_file = lock_file
        self.timeout = timeout
        self.acquired = False
    
    def __enter__(self):
        self.acquired = acquire_lock(self.lock_file, self.timeout)
        if not self.acquired:
            print(f"错误：无法获取文件锁，超时时间 {self.timeout} 秒")
            sys.exit(1)
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        release_lock(self.lock_file)
        return False


def ensure_data_file():
    """确保数据文件存在，如果不存在则创建"""
    if not os.path.exists(DATA_FILE):
        # 使用文件锁保护数据文件创建
        with FileLock(DATA_LOCK_FILE):
            # 双重检查，避免竞争条件
            if not os.path.exists(DATA_FILE):
                with open(DATA_FILE, 'w', newline='', encoding='utf-8') as f:
                    writer = csv.DictWriter(f, fieldnames=CSV_FIELDNAMES)
                    writer.writeheader()


def format_duration(seconds):
    """将秒数格式化为可读的时长格式"""
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    if hours > 0:
        return f"{hours}小时{minutes}分钟{seconds}秒"
    elif minutes > 0:
        return f"{minutes}分钟{secs}秒"
    else:
        return f"{secs}秒"


def format_id(record_id):
    """格式化ID显示，UUID只显示前8个字符"""
    # 如果是UUID格式（包含-），只显示前8个字符
    if '-' in record_id:
        return record_id[:8]
    return record_id


def cmd_start(args):
    """开始计时命令"""
    project = args.project or "默认项目"
    
    # 使用文件锁保护状态文件操作
    with FileLock(STATUS_LOCK_FILE):
        # 检查是否已有正在进行的计时
        if os.path.exists(STATUS_FILE):
            with open(STATUS_FILE, 'r', encoding='utf-8') as f:
                status = f.read().strip()
            if status:
                parts = status.split('|')
                if len(parts) >= 2:
                    existing_project = parts[0]
                    print(f"错误：已有正在进行的计时，项目：{existing_project}")
                    print("请先使用 'timer stop' 命令停止当前计时")
                    sys.exit(1)
        
        # 记录开始时间
        start_time = datetime.datetime.now().isoformat()
        status_content = f"{project}|{start_time}"
        
        ensure_config_dir()
        with open(STATUS_FILE, 'w', encoding='utf-8') as f:
            f.write(status_content)
    
    print(f"开始计时：项目 '{project}'")
    print(f"开始时间：{datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")


def cmd_stop(args):
    """停止计时命令"""
    # 使用文件锁保护状态文件操作
    with FileLock(STATUS_LOCK_FILE):
        if not os.path.exists(STATUS_FILE):
            print("错误：没有正在进行的计时")
            sys.exit(1)
        
        # 读取状态文件
        with open(STATUS_FILE, 'r', encoding='utf-8') as f:
            status = f.read().strip()
        
        if not status:
            print("错误：状态文件为空")
            sys.exit(1)
        
        parts = status.split('|')
        if len(parts) < 2:
            print("错误：状态文件格式不正确")
            sys.exit(1)
        
        project = parts[0]
        start_time_str = parts[1]
        
        # 解析开始时间
        try:
            start_time = datetime.datetime.fromisoformat(start_time_str)
        except ValueError:
            print("错误：无法解析开始时间")
            sys.exit(1)
        
        # 计算持续时间
        end_time = datetime.datetime.now()
        duration_seconds = (end_time - start_time).total_seconds()
        duration_str = format_duration(duration_seconds)
        
        # 生成UUID作为记录ID
        record_id = str(uuid.uuid4())
        date_str = start_time.strftime('%Y-%m-%d')
        
        # 保存到CSV文件（使用数据文件锁）
        ensure_config_dir()
        ensure_data_file()
        
        with FileLock(DATA_LOCK_FILE):
            with open(DATA_FILE, 'a', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=CSV_FIELDNAMES)
                writer.writerow({
                    "id": record_id,
                    "project": project,
                    "start_time": start_time.isoformat(),
                    "end_time": end_time.isoformat(),
                    "duration": duration_seconds,
                    "date": date_str
                })
        
        # 清除状态文件
        os.remove(STATUS_FILE)
    
    # 输出结果
    print(f"停止计时：项目 '{project}'")
    print(f"开始时间：{start_time.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"结束时间：{end_time.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"持续时间：{duration_str}")
    print(f"记录ID：{record_id[:8]}...")


def cmd_status(args):
    """查看当前计时状态"""
    if not os.path.exists(STATUS_FILE):
        print("当前没有正在进行的计时")
        return
    
    with open(STATUS_FILE, 'r', encoding='utf-8') as f:
        status = f.read().strip()
    
    if not status:
        print("当前没有正在进行的计时")
        return
    
    parts = status.split('|')
    if len(parts) < 2:
        print("状态文件格式不正确")
        return
    
    project = parts[0]
    start_time_str = parts[1]
    
    try:
        start_time = datetime.datetime.fromisoformat(start_time_str)
    except ValueError:
        print("无法解析开始时间")
        return
    
    current_time = datetime.datetime.now()
    duration_seconds = (current_time - start_time).total_seconds()
    duration_str = format_duration(duration_seconds)
    
    print(f"正在计时：项目 '{project}'")
    print(f"开始时间：{start_time.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"当前时间：{current_time.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"已持续：{duration_str}")


def load_records():
    """加载所有记录"""
    ensure_data_file()
    records = []
    
    # 使用文件锁保护数据文件读取
    with FileLock(DATA_LOCK_FILE):
        with open(DATA_FILE, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            for row in reader:
                records.append({
                    "id": row["id"],  # UUID是字符串，不再转换为int
                    "project": row["project"],
                    "start_time": row["start_time"],
                    "end_time": row["end_time"],
                    "duration": float(row["duration"]),
                    "date": row["date"]
                })
    
    return records


def get_week_start():
    """获取本周第一天（周一）"""
    today = datetime.date.today()
    return today - datetime.timedelta(days=today.weekday())


def get_month_start():
    """获取本月第一天"""
    today = datetime.date.today()
    return datetime.date(today.year, today.month, 1)


def cmd_report(args):
    """生成统计报表"""
    period = args.period or "week"
    
    # 确定时间范围
    today = datetime.date.today()
    if period == "week":
        start_date = get_week_start()
        end_date = start_date + datetime.timedelta(days=6)
        period_name = "本周"
    elif period == "month":
        start_date = get_month_start()
        # 获取本月最后一天
        if today.month == 12:
            end_date = datetime.date(today.year, 12, 31)
        else:
            end_date = datetime.date(today.year, today.month + 1, 1) - datetime.timedelta(days=1)
        period_name = "本月"
    else:
        print(f"错误：未知的时间周期 '{period}'")
        sys.exit(1)
    
    # 加载并过滤记录
    records = load_records()
    filtered_records = []
    
    for record in records:
        record_date = datetime.date.fromisoformat(record["date"])
        if start_date <= record_date <= end_date:
            filtered_records.append(record)
    
    if not filtered_records:
        print(f"{period_name}（{start_date} 至 {end_date}）没有工作记录")
        return
    
    # 按项目统计
    project_stats = {}
    total_seconds = 0
    
    for record in filtered_records:
        project = record["project"]
        duration = record["duration"]
        
        if project not in project_stats:
            project_stats[project] = 0
        project_stats[project] += duration
        total_seconds += duration
    
    # 生成报表
    print("=" * 60)
    print(f"工作时长统计报表 - {period_name}")
    print(f"时间范围：{start_date} 至 {end_date}")
    print("=" * 60)
    
    # 项目统计
    print("\n【按项目统计】")
    print("-" * 60)
    print(f"{'项目名称':<30} {'总时长':<20}")
    print("-" * 60)
    
    # 按时长排序
    sorted_projects = sorted(project_stats.items(), key=lambda x: x[1], reverse=True)
    
    for project, seconds in sorted_projects:
        duration_str = format_duration(seconds)
        hours = round(seconds / 3600, 2)
        print(f"{project:<30} {duration_str:<20} ({hours}小时)")
    
    # 总计
    print("-" * 60)
    total_duration_str = format_duration(total_seconds)
    total_hours = round(total_seconds / 3600, 2)
    print(f"{'总计':<30} {total_duration_str:<20} ({total_hours}小时)")
    
    # 详细记录
    print("\n【详细记录】")
    print("-" * 60)
    print(f"{'ID':<8} {'日期':<12} {'项目':<20} {'时长':<15}")
    print("-" * 60)
    
    for record in filtered_records:
        duration_str = format_duration(record["duration"])
        display_id = format_id(record["id"])
        print(f"{display_id:<8} {record['date']:<12} {record['project']:<20} {duration_str:<15}")
    
    print("=" * 60)


def cmd_list(args):
    """列出所有记录"""
    records = load_records()
    
    if not records:
        print("没有工作记录")
        return
    
    print("=" * 85)
    print("所有工作记录")
    print("=" * 85)
    print(f"{'ID':<8} {'日期':<12} {'项目':<20} {'开始时间':<20} {'结束时间':<20} {'时长':<15}")
    print("-" * 85)
    
    for record in records:
        start_time = datetime.datetime.fromisoformat(record["start_time"]).strftime('%Y-%m-%d %H:%M')
        end_time = datetime.datetime.fromisoformat(record["end_time"]).strftime('%Y-%m-%d %H:%M')
        duration_str = format_duration(record["duration"])
        display_id = format_id(record["id"])
        print(f"{display_id:<8} {record['date']:<12} {record['project']:<20} {start_time:<20} {end_time:<20} {duration_str:<15}")
    
    print("=" * 85)


def main():
    """主函数"""
    parser = argparse.ArgumentParser(
        description='工作时长统计命令行工具',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''
使用示例:
  timer start                # 开始默认项目的计时
  timer start -p "项目A"     # 开始指定项目的计时
  timer stop                 # 停止当前计时
  timer status               # 查看当前计时状态
  timer report               # 生成本周统计报表
  timer report -p month      # 生成本月统计报表
  timer list                 # 列出所有记录
        '''
    )
    
    # 创建子命令解析器
    subparsers = parser.add_subparsers(dest='command', help='可用命令')
    
    # start 命令
    parser_start = subparsers.add_parser('start', help='开始计时')
    parser_start.add_argument('-p', '--project', help='项目名称')
    parser_start.set_defaults(func=cmd_start)
    
    # stop 命令
    parser_stop = subparsers.add_parser('stop', help='停止计时')
    parser_stop.set_defaults(func=cmd_stop)
    
    # status 命令
    parser_status = subparsers.add_parser('status', help='查看当前计时状态')
    parser_status.set_defaults(func=cmd_status)
    
    # report 命令
    parser_report = subparsers.add_parser('report', help='生成统计报表')
    parser_report.add_argument('-p', '--period', choices=['week', 'month'], 
                              help='时间周期：week(本周) 或 month(本月)，默认本周')
    parser_report.set_defaults(func=cmd_report)
    
    # list 命令
    parser_list = subparsers.add_parser('list', help='列出所有记录')
    parser_list.set_defaults(func=cmd_list)
    
    # 解析参数
    args = parser.parse_args()
    
    # 如果没有提供命令，显示帮助信息
    if args.command is None:
        parser.print_help()
        return
    
    # 执行对应的命令函数
    args.func(args)


if __name__ == '__main__':
    main()
