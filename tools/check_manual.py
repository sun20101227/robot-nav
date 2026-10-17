import argparse
import json
from pathlib import Path

import pypdfium2 as pdfium
from pypdf import PdfReader


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('pdf', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    reader = PdfReader(args.pdf)
    texts = [page.extract_text() or '' for page in reader.pages]
    fonts = {}
    for page in reader.pages:
        for name, ref in page.get('/Resources', {}).get('/Font', {}).items():
            font = ref.get_object()
            descriptor = font.get('/FontDescriptor')
            embedded = False
            if descriptor:
                descriptor = descriptor.get_object()
                embedded = any(key in descriptor for key in ('/FontFile', '/FontFile2', '/FontFile3'))
            fonts[str(font.get('/BaseFont', name))] = embedded
    args.output.mkdir(parents=True, exist_ok=True)
    document = pdfium.PdfDocument(str(args.pdf))
    sample = sorted({0, 1, min(5, len(document) - 1), len(document) - 1})
    images = []
    for index in sample:
        image = args.output / f'page-{index + 1:02d}.png'
        document[index].render(scale=1.4).to_pil().save(image)
        images.append(str(image))
    print(json.dumps({'pages': len(reader.pages), 'bytes': args.pdf.stat().st_size, 'fonts': fonts, 'nonemptyPages': sum(bool(t.strip()) for t in texts), 'sampleText': texts[0][:200], 'rendered': images}, ensure_ascii=True, indent=2))


if __name__ == '__main__':
    main()
