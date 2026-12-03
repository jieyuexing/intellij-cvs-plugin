"""离线守护扩展 verifier 矩阵与参数化平台选择；加载/API 结果由真实 verifyPlugin 提供。"""
import os
from pathlib import Path

ROOT = Path(os.environ.get("CVS_TEST_ROOT", Path(__file__).resolve().parents[4]))


def check(text: str) -> None:
    assert "Applications/IntelliJ IDEA" not in text, "不得写死本机 IDEA 路径"
    assert "localPlatformPath" in text, "缺少显式本地平台参数 localPlatformPath"
    assert 'create("IU", "2023.2.8")' in text, "缺少 IDEA 下界"
    assert 'create("IU", "2026.3.1")' in text, "缺少 IDEA 上界"
    assert "verifyLocalIde" in text, "缺少可选本地 verifier 覆盖参数 verifyLocalIde"
    assert 'create("IU", "2024.3.6")' in text, "缺少 IDEA 中间版本"
    assert 'create("WS", "2026.2")' in text, "缺少非 Java IDE"
    assert "verifyCrossProduct" in text, "跨产品调查应可显式运行"


if __name__ == "__main__":
    check((ROOT / "build.gradle.kts").read_text(encoding="utf-8"))
    print("verifier 四目标矩阵与参数化平台：通过")
