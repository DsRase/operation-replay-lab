from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile


def package(entries):
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for name, value in entries.items():
            archive.writestr(name, value)
    return output.getvalue()


def fixture(kind):
    if kind == "csv":
        return b"name,email\nAlice,a@example.test\nBob,b@example.test\n"
    if kind == "text":
        return b"first artifact\n"
    if kind == "docx":
        return package({
            "[Content_Types].xml": '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
            "word/document.xml": '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Introduction</w:t></w:r></w:p><w:p><w:r><w:t>Results</w:t></w:r></w:p></w:body></w:document>',
        })
    if kind == "pptx":
        return package({
            "[Content_Types].xml": '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
            "ppt/presentation.xml": '<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"/>',
            "ppt/slides/slide1.xml": '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"><p:cSld><p:spTree>Offline Plic</p:spTree></p:cSld></p:sld>',
        })
    raise ValueError("unknown fixture kind")
