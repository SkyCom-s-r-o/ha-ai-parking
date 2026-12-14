from pathlib import Path
import zipfile
root=Path(__file__).resolve().parents[1]
src=root/"custom_components"/"skycom_ai_parking"
out=root/"dist"/"skycom_ai_parking.zip"
out.parent.mkdir(exist_ok=True)
with zipfile.ZipFile(out,"w",zipfile.ZIP_DEFLATED) as z:
    for p in sorted(src.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts:
            z.write(p,p.relative_to(src))
with zipfile.ZipFile(out) as z:
    assert z.testzip() is None
    assert "manifest.json" in z.namelist()
print(out)
