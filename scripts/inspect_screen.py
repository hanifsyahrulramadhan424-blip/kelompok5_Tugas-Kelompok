"""Skrip bantu untuk menginspeksi seluruh teks dan elemen UI pada layar HP saat ini.

Cara pakai:
    python scripts/inspect_screen.py [nama_label]
Contoh:
    python scripts/inspect_screen.py match_details
    python scripts/inspect_screen.py match_stats
    python scripts/inspect_screen.py match_lineups
"""

from pathlib import Path
import sys
import xml.etree.ElementTree as ET
import uiautomator2 as u2


def main():
    label = sys.argv[1] if len(sys.argv) > 1 else "screen"
    dump_dir = Path(__file__).resolve().parent.parent / "debug_dumps"
    dump_dir.mkdir(exist_ok=True)

    print("Menghubungkan ke HP Android...")
    d = u2.connect()
    current = d.app_current()
    print(f"Aplikasi aktif: {current.get('package')} / {current.get('activity')}")

    xml_content = d.dump_hierarchy()
    xml_path = dump_dir / f"{label}_hierarchy.xml"
    xml_path.write_text(xml_content, encoding="utf-8")

    root = ET.fromstring(xml_content)
    lines = []
    for node in root.iter("node"):
        text = (node.attrib.get("text") or "").strip()
        desc = (node.attrib.get("content-desc") or "").strip()
        res_id = (node.attrib.get("resource-id") or "").strip()
        bounds = (node.attrib.get("bounds") or "").strip()
        if text or desc:
            short_id = res_id.split("/")[-1] if "/" in res_id else res_id
            lines.append(
                f"text={text!r} | desc={desc!r} | id={short_id!r} | bounds={bounds}"
            )

    txt_path = dump_dir / f"{label}_elements.txt"
    txt_path.write_text("\n".join(lines), encoding="utf-8")

    print(f"\nBerhasil mengekstrak {len(lines)} elemen berteks!")
    print(f"- File XML     : {xml_path}")
    print(f"- Daftar elemen: {txt_path}")
    print("\nCuplikan 25 elemen pertama:")
    for line in lines[:25]:
        print(" ", line)


if __name__ == "__main__":
    main()
