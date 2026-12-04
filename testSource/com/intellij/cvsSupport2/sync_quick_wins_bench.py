"""sync_quick_wins_test.py 同一套夹具的离线计时（文件名故意不匹配 *_test.py，CI 不收集）。

只量这几段代码在离线夹具里的耗时：绕开了 IDE 的文件系统层、带缓存的 Entries 读取和哈希缓存，
不能外推成真实 IDE 里同步快了多少。主指标仍是测试里的计数。
用法：python3 sync_quick_wins_bench.py [--files 20000] [--dirs 2000] [--flat 5000] [--q1-mb 10] [--runs 5]
"""
import argparse
import importlib.util
from pathlib import Path
import shutil
import statistics
import sys
import tempfile

sys.dont_write_bytecode = True  # 导入测试模块时不在 testSource 下留 __pycache__
spec = importlib.util.spec_from_file_location("sync_quick_wins_test", Path(__file__).with_name("sync_quick_wins_test.py"))
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)


def build_bench_scan_tree(root, files, dirs, flat):
    """dirs 个目录（含 1 个 flat 平铺目录），共 files 个文件，其余文件均摊到普通目录。"""
    others = max(dirs - 1, 1)
    per_dir = max((files - flat) // others, 1)
    names = [f"d{i:05d}" for i in range(others)]
    fixture.cvs_dir(root, "module", [f"D/{name}////" for name in names] + ["D/flat////"])
    for name in names:
        fixture.flat_directory(root / name, f"module/{name}", per_dir, tracked_every=20)
    fixture.flat_directory(root / "flat", "module/flat", flat, tracked_every=20)


def build_prune_bench_tree(root, dirs, empty_every):
    """每组 1 个父目录 + 9 个子目录，全都带一个已入库文件；每 empty_every 个子目录换成只剩 CVS 的空目录。
    empty_every=1 时子目录全空（大量可删）；较大时接近常见大仓：绝大多数目录有文件，少量空目录可删。"""
    groups = max(dirs // 10, 1)
    for g in range(groups):
        group = root / f"g{g:04d}"
        children = [f"c{c}" for c in range(9)]
        fixture.cvs_dir(group, f"module/{group.name}", [fixture.entry("keep.txt")] + [f"D/{c}////" for c in children])
        fixture.put(group / "keep.txt", b"keep\n", fixture.BASE_EPOCH)
        for c, child in enumerate(children):
            empty = (g * 9 + c) % empty_every == 0
            fixture.cvs_dir(group / child, f"module/{group.name}/{child}", [] if empty else [fixture.entry("keep.txt")])
            if not empty:
                fixture.put(group / child / "keep.txt", b"keep\n", fixture.BASE_EPOCH)
    fixture.cvs_dir(root, "module", [f"D/g{g:04d}////" for g in range(groups)])
    return groups * 10 + 1


def median_line(label, rows, extra):
    times = [float(r["ms"]) for r in rows]
    detail = " ".join(f"{key}={rows[-1][key]}" for key in extra)
    print(f"{label}: 中位数 {statistics.median(times):.1f} ms（{len(times)} 次：{', '.join(f'{t:.1f}' for t in times)}） {detail}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--files", type=int, default=20000)
    parser.add_argument("--dirs", type=int, default=2000)
    parser.add_argument("--flat", type=int, default=5000)
    parser.add_argument("--q1-mb", type=int, default=10)
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args()
    print(f"源码：{fixture.ROOT}  规模：约 {args.files} 文件 / {args.dirs} 目录 / 平铺 {args.flat}；Q1 {args.q1_mb} MB 单字节调用；每项 {args.runs} 次取中位数")
    with tempfile.TemporaryDirectory(prefix="cvs-sync-quick-wins-bench-") as temporary:
        base = Path(temporary)
        q1, scan, prune = base / "q1", base / "scan", base / "prune"
        fixture.compile_q1(q1)
        fixture.compile_scan(scan)
        fixture.compile_prune(prune)

        rows = fixture.run_java(q1, "StatisticsHarness", "bench", args.q1_mb * 1024 * 1024, args.runs)
        median_line("Q1 ReadWriteStatistics.read(1) × 全部字节", rows, ["setText", "distinct"])

        work = base / "work"
        build_bench_scan_tree(work, args.files, args.dirs, args.flat)
        # 同一 JVM 先多跑 1 次预热，丢弃
        rows = fixture.run_java(scan, "ScanHarness", work, fixture.KB_LIMIT_NO_BATCH, args.runs + 1)[1:]
        median_line("Q2 UpdateCommand.execute（启用分批、未超阈值）", rows, ["rootScans", "dirReads", "isModified", "bytes"])
        rows = fixture.run_java(scan, "ScanHarness", work, 0, args.runs + 1)[1:]
        median_line("Q3 UpdateCommand.execute（不分批，单遍扫描）", rows, ["rootScans", "dirReads", "localFiles"])
        rows = fixture.run_java(scan, "ScanHarness", work, 0, args.runs + 1, "/flat")[1:]
        median_line(f"Q3 只扫平铺目录（{args.flat} 文件）", rows, ["rootScans", "dirReads", "localFiles"])

        for label, empty_every in (("常见大仓：每 50 个子目录 1 个空", 50), ("子目录全空", 1)):
            rows = []
            for i in range(args.runs):
                tree = base / f"prune-{i}"
                total = build_prune_bench_tree(tree, args.dirs, empty_every)
                rows.extend(fixture.run_java(prune, "PruneHarness", tree))
                shutil.rmtree(tree)
            median_line(f"Q4 IOFilesBasedDirectoryPruner.execute（{total} 个 CVS 目录，{label}）", rows, ["prunerReads", "removeReads", "removes"])


if __name__ == "__main__":
    main()
