#!/usr/bin/env python3
"""Patch .github/workflows/new_auto_post.yml to use procedural 9:16 backgrounds."""

from pathlib import Path

WORKFLOW_PATH = Path(".github/workflows/new_auto_post.yml")

OLD_BLOCK = """if not (try_gemini_image(en_line, l_img) or try_hf_image(en_line, l_img)):
                  build_rich_graphic(idx, l_img)"""

NEW_BLOCK = """run_seed = int(os.environ.get("GITHUB_RUN_NUMBER", "1")) * 100 + idx
              local_bg = f"assets/backgrounds/bg_{idx}.jpg"
              if os.path.exists(local_bg):
                  from PIL import Image
                  save_cover_crop(Image.open(local_bg), l_img)
                  print(f"T2I SOURCE=local-bg line {idx}")
              else:
                  try:
                      from scripts.procedural_bg import generate_procedural_bg
                      generate_procedural_bg(l_img, seed=run_seed, mode="hybrid")
                      print(f"T2I SOURCE=procedural-bg line {idx}")
                  except Exception as exc:
                      print(f"PROCEDURAL FALLBACK ERR line {idx}: {exc}")
                      if not (try_gemini_image(en_line, l_img) or try_hf_image(en_line, l_img)):
                          build_rich_graphic(idx, l_img)"""


def main() -> None:
    text = WORKFLOW_PATH.read_text(encoding="utf-8")
    if "T2I SOURCE=procedural-bg" in text:
        print("Workflow already patched.")
        return
    if OLD_BLOCK not in text:
        raise SystemExit("Target fallback block not found in .github/workflows/new_auto_post.yml")
    WORKFLOW_PATH.write_text(text.replace(OLD_BLOCK, NEW_BLOCK, 1), encoding="utf-8")
    print("Patched .github/workflows/new_auto_post.yml successfully.")


if __name__ == "__main__":
    main()
