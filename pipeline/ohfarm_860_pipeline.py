import os
import json
import argparse
from pathlib import Path
from PIL import Image, ImageOps

DEFAULT_CONFIG = {
    "canvas_width": 860,
    "bg_primary": "#F8F6F2",
    "bg_secondary": "#EFECE6",
    "bg_white": "#FFFFFF",
    "accent_brown": "#6E3B23",
    "accent_green": "#233D2E",
    "min_body_px": 30,
    "min_sub_px": 26,
    "max_gif_bytes": 5 * 1024 * 1024,
    "max_lines_per_para": 3,
    "forbidden_words": ["1등", "최고", "대박", "인생", "완치", "100% 보장", "무조건"],
    "required_faq_keywords": ["보관", "섭취", "소비기한", "배송"],
}

def resize_to_860(src_path: Path, dst_path: Path, canvas_width: int = 860) -> dict:
    with Image.open(src_path) as img:
        img = ImageOps.exif_transpose(img)
        orig_w, orig_h = img.size
        scale = canvas_width / float(orig_w)
        new_h = max(1, int(round(orig_h * scale)))

        if src_path.suffix.lower() == ".png" and img.mode in ("RGBA", "LA"):
            resized = img.convert("RGBA").resize((canvas_width, new_h), Image.Resampling.LANCZOS)
            out_file = dst_path.with_suffix(".png")
            resized.save(out_file, optimize=True)
        else:
            rgb = img.convert("RGB")
            resized = rgb.resize((canvas_width, new_h), Image.Resampling.LANCZOS)
            out_file = dst_path.with_suffix(".jpg")
            resized.save(out_file, format="JPEG", quality=86, optimize=True)

        return {
            "source": src_path.name,
            "output": out_file.name,
            "original_size": f"{orig_w}x{orig_h}",
            "rendered_size": f"{canvas_width}x{new_h}",
            "file_bytes": out_file.stat().st_size,
        }

def run_qa_checks(payload: dict, rendered_images: list, config: dict = DEFAULT_CONFIG) -> dict:
    issues = []
    warnings = []

    pre = payload.get("pre_render_lock", {})
    blocks = {b["block_no"]: b for b in payload.get("blocks", [])}

    if pre.get("cumulative_sales_krw", 0) <= 1000 or not pre.get("has_sales_evidence", False):
        if blocks.get(3, {}).get("enabled") is True:
            issues.append("[블록03] 실데이터 없음 또는 누적매출 1,000만원 이하인데 enabled=True 상태입니다.")

    if not pre.get("has_valid_certification", False):
        if blocks.get(4, {}).get("enabled") is True:
            issues.append("[블록04] 유효 인증 증빙이 없는데 enabled=True 상태입니다.")

    if pre.get("five_star_review_count", 0) <= 10:
        if blocks.get(5, {}).get("enabled") is True:
            issues.append("[블록05] 5점 리뷰 10개 이하인데 enabled=True 상태입니다.")

    def check_text(label: str, text: str):
        if not text:
            return
        for word in config["forbidden_words"]:
            if word in text:
                warnings.append(f"[{label}] 과장/근거 확인 필요 표현 포함: '{word}'")
        for line in text.split("\n"):
            if len(line.strip()) > 65:
                warnings.append(f"[{label}] 모바일(390px) 2~3줄 초과 우려 문장(65자 초과): '{line[:30]}...'")

    for b_no, b in blocks.items():
        if not b.get("enabled"):
            continue
        copy_obj = b.get("copy", {})
        if isinstance(copy_obj, dict):
            for k, v in copy_obj.items():
                if isinstance(v, str):
                    check_text(f"블록{b_no:02d}.{k}", v)

    b12_text = json.dumps(blocks.get(12, {}), ensure_ascii=False)
    b13_text = json.dumps(blocks.get(13, {}), ensure_ascii=False)
    for kw in config["required_faq_keywords"]:
        if kw not in b13_text:
            issues.append(f"[블록13 FAQ] 필수 키워드 '{kw}'가 누락되었습니다.")

    if ("0~5℃" in b12_text) and ("0~5℃" not in b13_text):
        warnings.append("[블록12↔13] 보관 온도(0~5℃) 기준이 FAQ에 동일하게 반영되었는지 확인하세요.")

    for item in rendered_images:
        if not item["rendered_size"].startswith(f"{config['canvas_width']}x"):
            issues.append(f"[이미지 {item['output']}] 가로 폭 {config['canvas_width']}px 불일치: {item['rendered_size']}")

    return {
        "passed": len(issues) == 0,
        "issue_count": len(issues),
        "warning_count": len(warnings),
        "issues": issues,
        "warnings": warnings,
    }

def build_html_from_payload(payload: dict, rendered_map: dict, config: dict = DEFAULT_CONFIG) -> str:
    blocks = {b["block_no"]: b for b in payload.get("blocks", []) if b.get("enabled")}
    sections_html = []

    def img_src(filename: str) -> str:
        stem = Path(filename).stem
        if stem in rendered_map:
            return f"images_860/{rendered_map[stem]}"
        return f"images_860/{filename}"

    if 1 in blocks:
        b1 = blocks[1]
        c1 = b1.get("copy", {})
        fb = b1.get("assets", {}).get("fallback_image", "생굴무침.jpg")
        sections_html.append(f"""
        <section class="block bg-warm">
          <span class="eyebrow">{c1.get("eyebrow", "")}</span>
          <h1 class="hero-title">{c1.get("headline", "")}</h1>
          <p class="body-txt">{c1.get("subheadline", "").replace("\n", "<br>")}</p>
          <div class="img-box"><img src="{img_src(fb)}" alt="{c1.get("headline", "")}"></div>
        </section>""")

    if 2 in blocks:
        b2 = blocks[2]
        c2 = b2.get("copy", {})
        sections_html.append(f"""
        <section class="block bg-sand">
          <span class="eyebrow">CHECK POINT</span>
          <h2 class="sec-title">{c2.get("problem", "").replace("\n", "<br>")}</h2>
          <div class="card"><span class="tag-pill">추천 대상</span><p class="body-txt">{c2.get("target_line", "")}</p></div>
          <p class="body-txt" style="margin-top:32px;font-weight:700;color:{config["accent_brown"]};">{c2.get("solution_bridge", "")}</p>
        </section>""")

    if 6 in blocks:
        b6 = blocks[6]
        c6 = b6.get("copy", {})
        im6 = b6.get("assets", {}).get("image", "1000x1000.jpg")
        sections_html.append(f"""
        <section class="block bg-deep-brown">
          <span class="eyebrow">OHFARM SIGNATURE</span>
          <h2 class="sec-title">{c6.get("core_point", "")}</h2>
          <p class="body-txt" style="color:#F8F6F2;">{c6.get("evidence_line", "")}</p>
          <div class="img-box"><img src="{img_src(im6)}" alt="{c6.get("core_point", "")}"></div>
        </section>""")

    if 7 in blocks:
        pts_html = []
        for pt in blocks[7].get("points", []):
            asset_name = pt.get("asset", "").split(" ")[0]
            img_block = f'<div class="img-box"><img src="{img_src(asset_name)}" alt="{pt.get("title", "")}"></div>' if asset_name else ""
            pts_html.append(f"""
            <div style="margin-top:48px;">
              <div class="point-num">POINT {pt.get("code", "")}</div>
              <h3 class="sub-title">{pt.get("title", "")}</h3>
              <p class="body-txt">{pt.get("desc", "")}</p>
              {img_block}
            </div>""")
        sections_html.append(f"""
        <section class="block bg-white">
          <span class="eyebrow">KEY SELLING POINTS</span>
          <h2 class="sec-title">한 젓가락만 집어도 다른 이유</h2>
          {"".join(pts_html)}
        </section>""")

    if 8 in blocks:
        b8 = blocks[8]
        c8 = b8.get("copy", {})
        im8 = b8.get("assets", {}).get("image", "생굴무침 (2).jpg")
        sections_html.append(f"""
        <section class="block bg-warm">
          <span class="eyebrow">PRODUCER STORY</span>
          <h2 class="sec-title">{c8.get("title", "")}</h2>
          <p class="body-txt">{c8.get("body", "").replace("\n", "<br>")}</p>
          <div class="img-box"><img src="{img_src(im8)}" alt="{c8.get("title", "")}"></div>
        </section>""")

    if 9 in blocks:
        steps_html = "".join([
            f'<div class="step-item"><span class="step-badge">0{i+1}</span><p class="body-txt">{st}</p></div>'
            for i, st in enumerate(blocks[9].get("steps", []))
        ])
        sections_html.append(f"""
        <section class="block bg-sand">
          <span class="eyebrow">PROCESS</span>
          <h2 class="sec-title">생산 및 포장 공정</h2>
          <div class="card">{steps_html}</div>
        </section>""")

    if 10 in blocks or 11 in blocks:
        b10 = blocks.get(10, {})
        b11 = blocks.get(11, {})
        im10 = b10.get("assets", {}).get("image", "")
        img_10 = f'<div class="img-box" style="max-width:540px;margin:32px auto;"><img src="{img_src(im10)}" alt="구성품"></div>' if im10 else ""
        rec_html = "".join([f'<p class="body-txt" style="margin-bottom:12px;">{r}</p>' for r in b11.get("recipes", [])])
        sections_html.append(f"""
        <section class="block bg-white">
          <span class="eyebrow">OPTION & RECIPE</span>
          <h2 class="sec-title">{b10.get("copy", {}).get("spec_summary", "상품 구성 및 활용법")}</h2>
          {img_10}
          <div class="card bg-warm">
            <h3 class="sub-title">추천 활용법</h3>
            {rec_html}
            <p class="sub-txt" style="margin-top:16px;">{b11.get("notice", "")}</p>
          </div>
        </section>""")

    if 12 in blocks:
        b12 = blocks[12]
        sections_html.append(f"""
        <section class="block bg-sand">
          <span class="eyebrow">PACKAGING & STORAGE</span>
          <h2 class="sec-title">포장 및 보관·섭취 안내</h2>
          <div class="card">
            <p class="body-txt"><strong>포장:</strong> {b12.get("packaging", "")}</p>
            <p class="body-txt" style="margin-top:20px;"><strong>보관·섭취:</strong> {b12.get("storage_single_source", "")}</p>
          </div>
        </section>""")

    if 13 in blocks:
        faq_html = "".join([
            f'<div class="faq-item"><div class="faq-q">{item.get("q", "")}</div><p class="body-txt">{item.get("a", "")}</p></div>'
            for item in blocks[13].get("items", [])
        ])
        sections_html.append(f"""
        <section class="block bg-white">
          <span class="eyebrow">FAQ</span>
          <h2 class="sec-title">자주 묻는 질문</h2>
          {faq_html}
        </section>""")

    if 14 in blocks:
        rows_html = "".join([
            f'<tr><th>{k}</th><td>{v}</td></tr>'
            for k, v in blocks[14].get("items", {}).items()
        ])
        sections_html.append(f"""
        <section class="block bg-warm">
          <span class="eyebrow">PRODUCT INFO</span>
          <h2 class="sec-title">식품표시사항 및 정보고시</h2>
          <table class="spec-table">{rows_html}</table>
        </section>""")

    if 15 in blocks:
        li_html = "".join([f'<li>{n}</li>' for n in blocks[15].get("notices", [])])
        sections_html.append(f"""
        <section class="block bg-white">
          <span class="eyebrow">NOTICE</span>
          <h2 class="sec-title">배송 및 구매 참고</h2>
          <ul class="notice-list">{li_html}</ul>
        </section>""")

    if 16 in blocks:
        c16 = blocks[16].get("copy", {})
        sections_html.append(f"""
        <section class="block bg-deep-green" style="text-align:center;">
          <span class="eyebrow">OHFARM</span>
          <h2 class="sec-title">{c16.get("closing_line", "")}</h2>
          <p class="body-txt" style="color:#E8D7C8;">{c16.get("benefit_note", "")}</p>
        </section>""")

    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{payload.get("pre_render_lock", {}).get("product_name", "상세페이지")}</title>
<style>
  @import url('https://cdn.jsdelivr.net/gh/orioncactus/pretendard/dist/web/static/pretendard.css');
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ background:#E5E2DC; font-family:'Pretendard',-apple-system,'Malgun Gothic',sans-serif; color:#222222; line-height:1.65; }}
  .canvas-860 {{ width:860px; margin:0 auto; background:#F8F6F2; overflow:hidden; }}
  .block {{ padding:84px 56px; border-bottom:1px solid #E6E1D8; }}
  .bg-warm {{ background:#F8F6F2; }}
  .bg-sand {{ background:#EFECE6; }}
  .bg-white {{ background:#FFFFFF; }}
  .bg-deep-brown {{ background:#6E3B23; color:#FFFFFF; }}
  .bg-deep-green {{ background:#233D2E; color:#FFFFFF; }}
  .eyebrow {{ display:inline-block; font-size:26px; font-weight:600; color:#6E3B23; margin-bottom:16px; }}
  .bg-deep-brown .eyebrow, .bg-deep-green .eyebrow {{ color:#E8D7C8; }}
  h1.hero-title {{ font-size:48px; font-weight:800; line-height:1.28; margin-bottom:20px; color:#1F2421; }}
  h2.sec-title {{ font-size:40px; font-weight:700; line-height:1.32; margin-bottom:24px; }}
  h3.sub-title {{ font-size:32px; font-weight:700; line-height:1.38; margin-bottom:14px; }}
  p.body-txt {{ font-size:30px; font-weight:400; line-height:1.62; }}
  p.sub-txt {{ font-size:26px; color:#5A5A5A; line-height:1.55; }}
  .img-box {{ width:100%; border-radius:12px; overflow:hidden; margin:36px 0; background:#EAE5DC; }}
  .img-box img {{ width:100%; height:auto; display:block; }}
  .card {{ background:#FFFFFF; border-radius:12px; padding:36px; margin-top:28px; border:1px solid #E4DFD5; }}
  .tag-pill {{ display:inline-block; background:#6E3B23; color:#FFFFFF; font-size:24px; font-weight:700; padding:8px 20px; border-radius:999px; margin-bottom:18px; }}
  .point-num {{ font-size:26px; font-weight:800; color:#6E3B23; margin-bottom:8px; }}
  .step-item {{ display:flex; gap:20px; align-items:flex-start; padding:24px 0; border-bottom:1px solid #E4DFD5; }}
  .step-item:last-child {{ border-bottom:none; }}
  .step-badge {{ flex-shrink:0; background:#233D2E; color:#FFFFFF; font-size:24px; font-weight:700; padding:8px 18px; border-radius:8px; }}
  table.spec-table {{ width:100%; border-collapse:collapse; margin-top:24px; font-size:26px; }}
  table.spec-table th, table.spec-table td {{ padding:20px 18px; border-bottom:1px solid #DDD7CC; text-align:left; vertical-align:top; }}
  table.spec-table th {{ width:28%; background:#EFECE6; font-weight:700; }}
  .faq-item {{ padding:28px 0; border-bottom:1px solid #E2DDD3; }}
  .faq-q {{ font-size:30px; font-weight:700; color:#6E3B23; margin-bottom:12px; }}
  .notice-list {{ list-style:none; margin-top:20px; }}
  .notice-list li {{ font-size:26px; color:#444444; padding-left:24px; position:relative; margin-bottom:14px; }}
  .notice-list li::before {{ content:"•"; position:absolute; left:0; color:#6E3B23; font-weight:700; }}
</style>
</head>
<body>
<div class="canvas-860">
{"".join(sections_html)}
</div>
</body>
</html>"""

def main():
    parser = argparse.ArgumentParser(description="OHFARM 860px 상세페이지 GitHub Actions 파이프라인")
    parser.add_argument("--json", required=True)
    parser.add_argument("--assets-dir", required=True)
    parser.add_argument("--out-dir", default="output_860")
    args = parser.parse_args()

    json_path = Path(args.json)
    assets_dir = Path(args.assets_dir)
    out_dir = Path(args.out_dir)
    img_out_dir = out_dir / "images_860"
    img_out_dir.mkdir(parents=True, exist_ok=True)

    with open(json_path, "r", encoding="utf-8") as f:
        payload = json.load(f)

    rendered = []
    rendered_map = {}
    exts = {".jpg", ".jpeg", ".png", ".webp"}
    if assets_dir.exists():
        for p in sorted(assets_dir.iterdir()):
            if p.is_file() and p.suffix.lower() in exts:
                info = resize_to_860(p, img_out_dir / p.stem, DEFAULT_CONFIG["canvas_width"])
                rendered.append(info)
                rendered_map[p.stem] = info["output"]

    qa_report = run_qa_checks(payload, rendered, DEFAULT_CONFIG)
    html_str = build_html_from_payload(payload, rendered_map, DEFAULT_CONFIG)
    html_path = out_dir / "detail_page_860.html"
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(html_str)

    report_path = out_dir / "qa_report.json"
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump({
            "rendered_images": rendered,
            "qa_report": qa_report,
            "html_file": str(html_path),
        }, f, ensure_ascii=False, indent=2)

    print(f"완료: 이미지 {len(rendered)}건, HTML 생성({html_path}), QA 이슈 {qa_report['issue_count']}건, 경고 {qa_report['warning_count']}건")

if __name__ == "__main__":
    main()