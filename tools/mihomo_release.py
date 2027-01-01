import gzip
import hashlib
import os
import zipfile
from io import BytesIO
from pathlib import Path

if __package__:
    from . import xray_release as releases
else:
    import xray_release as releases


def download_mihomo(system, arch, directory):
    release = releases._read_json("https://api.github.com/repos/MetaCubeX/mihomo/releases/latest")
    platform = "darwin" if system == "macos" else system
    cpu = {"x64": "amd64", "x86": "386", "arm64": "arm64"}[arch]
    windows = system == "windows"
    suffix = ".zip" if windows else ".gz"
    name = f"mihomo-{platform}-{cpu}-{release['tag_name']}{suffix}"
    asset = next(item for item in release["assets"] if item["name"] == name)
    data = releases._read_bytes(asset["browser_download_url"])
    if asset.get("digest") and asset["digest"] != "sha256:" + hashlib.sha256(data).hexdigest():
        raise ValueError("Mihomo checksum mismatch")
    if windows:
        with zipfile.ZipFile(BytesIO(data)) as archive:
            member, = [item for item in archive.namelist() if item.endswith(".exe")]
            binary = archive.read(member)
    else:
        binary = gzip.decompress(data)
    path = Path(directory) / ("mihomo.exe" if windows else "mihomo")
    path.parent.mkdir(parents=True, exist_ok=True)
    staging = path.with_suffix(".new")
    staging.write_bytes(binary)
    staging.chmod(0o755)
    os.replace(staging, path)
    print(f"Installed {path} {release['tag_name']}")


if __name__ == "__main__":
    download_mihomo(releases.detect_os(), releases.detect_arch(), Path(__file__).resolve().parents[1] / "bin/mihomo")
