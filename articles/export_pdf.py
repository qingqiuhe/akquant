#!/usr/bin/env python3
"""
将 Markdown 文章导出为 PDF
流程: pandoc (md→HTML with embedded images) → Chrome headless (HTML→PDF)
依赖: brew install pandoc, Google Chrome
"""

import os
import subprocess
import sys

ARTICLE_DIR = os.path.dirname(os.path.abspath(__file__))
MD_PATH = os.path.join(ARTICLE_DIR, "etf_rescue_signal_article.md")
PDF_PATH = os.path.join(ARTICLE_DIR, "etf_rescue_signal_article.pdf")

CHROME_PATHS = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "google-chrome-stable",
    "chromium",
]

CSS_INJECT = """
<style>
body {
    font-family: "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
    font-size: 12pt; line-height: 1.8; color: #333; max-width: 800px; margin: 0 auto; padding: 20px;
}
h1 { font-size: 22pt; color: #2c3e50; text-align: center; border-bottom: 2px solid #3498db; padding-bottom: 8px; }
h2 { font-size: 16pt; color: #2c3e50; border-left: 4px solid #3498db; padding-left: 10px; margin-top: 1.5em; }
h3 { font-size: 13pt; color: #34495e; }
blockquote { border-left: 4px solid #e74c3c; background: #fdf2f0; padding: 10px 15px; margin: 1em 0; }
table { width: 100%; border-collapse: collapse; margin: 1em 0; font-size: 10pt; }
th { background: #2c3e50; color: white; padding: 8px; }
td { padding: 6px 8px; border-bottom: 1px solid #ddd; }
tr:nth-child(even) { background: #f8f9fa; }
code { background: #f4f4f4; padding: 2px 5px; border-radius: 3px; font-family: Menlo, monospace; font-size: 10pt; }
pre { background: #f4f4f4; padding: 12px; border-radius: 6px; overflow-x: auto; }
img { max-width: 100%; border: 1px solid #e0e0e0; border-radius: 4px; margin: 10px auto; display: block; }
em { color: #666; font-size: 10pt; }
hr { border: none; border-top: 1px solid #ddd; margin: 2em 0; }
strong { color: #c0392b; }
@media print {
    body { max-width: none; padding: 0; }
    @page {
        size: A4;
        margin: 2cm 2.5cm 2.5cm 2.5cm;
        @bottom-center {
            content: counter(page);
            font-size: 9pt;
            color: #999;
        }
    }
}
</style>
"""


def find_chrome():
    for p in CHROME_PATHS:
        if os.path.exists(p):
            return p
    for name in ["google-chrome-stable", "chromium"]:
        result = subprocess.run(["which", name], capture_output=True, text=True)
        if result.returncode == 0:
            return result.stdout.strip()
    return None


def main():
    # Step 1: pandoc → standalone HTML with embedded images
    print("Step 1: Markdown → HTML (pandoc, 图片内嵌)...")
    html_path = os.path.join(ARTICLE_DIR, "etf_rescue_signal_article.html")

    cmd_html = [
        "pandoc",
        MD_PATH,
        "-o", html_path,
        "--standalone",
        "--embed-resources",
        "--resource-path", ARTICLE_DIR,
        "--metadata", "title=ETF护盘信号策略研究",
    ]
    result = subprocess.run(cmd_html, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"❌ pandoc 失败:\n{result.stderr}")
        sys.exit(1)

    # Inject custom CSS into the HTML
    with open(html_path, "r", encoding="utf-8") as f:
        html_content = f.read()
    html_content = html_content.replace("</head>", CSS_INJECT + "\n</head>")
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(html_content)

    html_size = os.path.getsize(html_path) / 1024
    print(f"  HTML: {html_path} ({html_size:.0f} KB)")

    # Step 2: Chrome headless → PDF
    chrome = find_chrome()
    if not chrome:
        print("⚠ 未找到 Chrome，请手动用浏览器打开 HTML 后 Cmd+P 打印为 PDF")
        print(f"  HTML 文件: {html_path}")
        sys.exit(0)

    print("Step 2: HTML → PDF (Chrome headless, no header/footer)...")
    # --print-to-pdf-no-header removes Chrome default header (title, date, URL, page#)
    # Page numbers are rendered via CSS @page @bottom-center counter
    cmd_pdf = [
        chrome,
        "--headless",
        "--disable-gpu",
        "--no-sandbox",
        f"--print-to-pdf={PDF_PATH}",
        "--print-to-pdf-no-header",
        f"file://{html_path}",
    ]
    result = subprocess.run(cmd_pdf, capture_output=True, text=True, timeout=60)

    if result.returncode != 0 or not os.path.exists(PDF_PATH) or os.path.getsize(PDF_PATH) == 0:
        print(f"⚠ Chrome PDF 生成可能有问题: {result.stderr[:200] if result.stderr else 'unknown'}")
        print(f"  你可以手动打开 {html_path} 后 Cmd+P 打印为 PDF")
        sys.exit(1)

    pdf_size = os.path.getsize(PDF_PATH) / 1024
    print(f"✅ PDF 已导出: {PDF_PATH} ({pdf_size:.0f} KB)")


if __name__ == "__main__":
    main()
