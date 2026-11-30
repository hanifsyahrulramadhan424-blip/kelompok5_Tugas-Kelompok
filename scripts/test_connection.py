"""Skrip uji koneksi ke HP Android dan membuka aplikasi SofaScore."""

from pathlib import Path
import time
import uiautomator2 as u2


def find_sofascore_package(device) -> str | None:
    """Mencari package name aplikasi SofaScore yang terpasang di HP."""
    packages = device.app_list()
    for pkg in packages:
        if "sofascore" in pkg.lower():
            return pkg
    return None


def main():
    print("1. Menghubungkan ke perangkat Android via ADB / uiautomator2...")
    d = u2.connect()

    info = d.info
    device_info = d.device_info
    print("   Berhasil terhubung!")
    print(f"   - Model     : {device_info.get('brand', '')} {device_info.get('model', '')}")
    print(f"   - Android   : {device_info.get('version', '')} (SDK {device_info.get('sdk', '')})")
    print(f"   - Resolusi  : {info.get('displayWidth')} x {info.get('displayHeight')}")
    print(f"   - Serial    : {d.serial}")

    print("\n2. Mencari aplikasi SofaScore di HP...")
    pkg = find_sofascore_package(d)
    if not pkg:
        print("   [GAGAL] Aplikasi SofaScore tidak ditemukan di HP.")
        print("   Pastikan SofaScore sudah ter-install dari Play Store.")
        return

    print(f"   Ditemukan package: {pkg}")

    print("\n3. Membuka aplikasi SofaScore di HP...")
    d.app_start(pkg)
    time.sleep(3)

    current = d.app_current()
    print(f"   Aplikasi aktif saat ini: {current.get('package')}")

    dump_dir = Path(__file__).resolve().parent.parent / "debug_dumps"
    dump_dir.mkdir(exist_ok=True)

    xml_path = dump_dir / "home_hierarchy.xml"
    xml_path.write_text(d.dump_hierarchy(), encoding="utf-8")
    print(f"\n4. Struktur layar tersimpan di: {xml_path}")
    print("\n[SUKSES] Koneksi Python -> HP Android -> SofaScore berjalan lancar!")


if __name__ == "__main__":
    main()
