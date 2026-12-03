"""离线守护 plugin.xml 的依赖声明：com.intellij.platform.vcs 只在 2026.3 起存在，必须保持可选，否则 2026.2 及更早装不上；可用 CVS_TEST_ROOT 跑红样本。"""
import os
from pathlib import Path
import xml.etree.ElementTree as ET


ROOT = Path(os.environ.get("CVS_TEST_ROOT", Path(__file__).resolve().parents[4]))
META = ROOT / "cvs-plugin/resources/META-INF"

depends = {d.text.strip(): d.attrib for d in ET.parse(META / "plugin.xml").getroot().findall("depends")}
assert "com.intellij.modules.vcs" in depends, "缺少对别名 com.intellij.modules.vcs 的依赖"
vcs_plugin = depends.get("com.intellij.platform.vcs")
assert vcs_plugin is not None, "缺少对 com.intellij.platform.vcs 的依赖，Plugin Verifier 在 2026.3 上会找不到 VCS 类"
assert vcs_plugin.get("optional") == "true", "对 com.intellij.platform.vcs 的依赖必须可选：2026.2 及更早没有这个插件"
assert (META / vcs_plugin.get("config-file", "")).is_file(), "可选依赖的 config-file 不存在"
for name, attrs in depends.items():
    assert name.startswith("com.intellij.modules.") or attrs.get("optional") == "true", f"必需依赖只能是平台别名：{name}"
print("plugin.xml 依赖声明：通过")
