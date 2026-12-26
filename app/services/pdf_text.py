"""Read public archive PDFs in a short-lived process. PDFium is not thread-safe."""
import json
import sys

import pypdfium2 as pdfium


def pages(data):
    output = []
    with pdfium.PdfDocument(data) as doc:
        for index in range(min(350, len(doc))):
            page = doc[index]
            try:
                text = page.get_textpage()
                try:
                    output.append(text.get_text_bounded()[:20000])
                finally:
                    text.close()
            finally:
                page.close()
    return output


if __name__ == "__main__":
    print(json.dumps(pages(sys.stdin.buffer.read())))
