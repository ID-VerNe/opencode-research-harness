"""Zero-manual local paper ingestion & optional paper-tools pipeline orchestrator."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import know_layer

PAPER_TOOLS = ROOT.parent / 'paper-tools'
VALID_STEPS = {'all', 'ocr', 'match', 'verify', 'report', 'bibtex', 'rename'}


def prep_status(article_dir=None, db_path=None):
    """Return desensitized readiness of paper-tools, API config presence, and target folder counts."""
    target = Path(article_dir) if article_dir else know_layer.PAPERS
    doi_script = PAPER_TOOLS / 'paper-prep' / 'scripts' / 'doi_pipeline.py'
    ocr_script = PAPER_TOOLS / 'DeepSeek-OCR' / 'ocr_cli.py'
    ocr_settings = PAPER_TOOLS / 'DeepSeek-OCR' / 'settings.json'
    toolkit_dir = PAPER_TOOLS / 'pdf-doi-toolkit'
    know_script = PAPER_TOOLS / 'know' / 'know.py'

    pdfs, mds, pdfs_without_md = 0, 0, 0
    if target.is_dir():
        files = know_layer._safe_walk(target)
        pdf_stems = set()
        md_parents = set()
        for f in files:
            suf = f.suffix.lower()
            if suf == '.pdf':
                pdfs += 1
                pdf_stems.add(f.with_suffix('').as_posix())
            elif suf == '.md':
                mds += 1
                md_parents.add(f.parent.as_posix())
        pdfs_without_md = sum(1 for stem in pdf_stems if stem not in md_parents)

    return dict(
        paper_prep_ready=doi_script.is_file() and toolkit_dir.is_dir(),
        ocr_cli_ready=ocr_script.is_file(),
        ocr_configured=ocr_settings.is_file() or bool(os.environ.get('DEEPSEEK_OCR_API_KEY')),
        llm_verify_configured=bool(os.environ.get('LLM_API_KEY')),
        know_ready=know_script.is_file(),
        folder_stats=dict(pdfs=pdfs, markdowns=mds, pdfs_without_companion_md=pdfs_without_md),
        kb=know_layer.validate_kb(db_path=db_path),
    )


def run_paper_prep(article_dir, step='all', llm_verify=False, dry_run=False):
    if step not in VALID_STEPS:
        raise ValueError(f'step 须为 {sorted(VALID_STEPS)} 之一。')
    script = PAPER_TOOLS / 'paper-prep' / 'scripts' / 'doi_pipeline.py'
    if not script.is_file():
        raise FileNotFoundError(f'未找到 paper-prep 入口：{script}')
    cmd = [sys.executable, '-B', '-X', 'utf8', str(script), '--article-dir', str(article_dir), '--step', step]
    if llm_verify:
        cmd.append('--llm-verify')
    if dry_run:
        cmd.append('--dry-run')
    env = os.environ.copy()
    extra_paths = [str(PAPER_TOOLS / 'pdf-doi-toolkit'), str(PAPER_TOOLS / 'paper-prep' / 'scripts')]
    env['PYTHONPATH'] = os.pathsep.join(extra_paths + ([env['PYTHONPATH']] if env.get('PYTHONPATH') else []))
    proc = subprocess.run(cmd, cwd=PAPER_TOOLS / 'paper-prep', env=env, capture_output=True, text=True, encoding='utf-8', errors='replace')
    if proc.returncode != 0:
        err_tail = (proc.stderr or proc.stdout or '').strip().splitlines()[-3:]
        raise RuntimeError(f'paper-prep 执行失败（exit={proc.returncode}）：' + ' | '.join(err_tail)[:400])
    return dict(prep_completed=True, step=step, dry_run=dry_run, llm_verify=llm_verify)


def run_know_ingest(ocr_dir, derived_dir, db_path, kb_dir, doi_map=None, metadata_dir=None, project='researchlab'):
    know_py = PAPER_TOOLS / 'know' / 'know.py'
    if not know_py.is_file():
        raise FileNotFoundError(f'未找到 know 入口：{know_py}')
    cmd = [sys.executable, '-B', '-X', 'utf8', str(know_py), 'ingest', str(ocr_dir), str(derived_dir),
           '--db', str(db_path), '--kb', str(kb_dir), '--project', project]
    if doi_map:
        cmd.extend(['--doi-map', str(doi_map)])
    if metadata_dir:
        cmd.extend(['--metadata-dir', str(metadata_dir)])
    proc = subprocess.run(cmd, cwd=PAPER_TOOLS / 'know', capture_output=True, text=True, encoding='utf-8', errors='replace')
    if proc.returncode != 0:
        err_tail = (proc.stderr or proc.stdout or '').strip().splitlines()[-3:]
        raise RuntimeError(f'know ingest 执行失败（exit={proc.returncode}）：' + ' | '.join(err_tail)[:400])
    return dict(ingested=True, project=project)


def main():
    parser = argparse.ArgumentParser(description='同步 ResearchLab/papers/ 至本地知识库索引，或按需调用 paper-tools 预处理流水线。')
    parser.add_argument('--status', action='store_true', help='查看 paper-tools 与本地知识库就绪状态（不输出密钥）。')
    parser.add_argument('--sync-only', action='store_true', help='仅执行零 LLM、零网络的增量段落索引（默认）。')
    parser.add_argument('--with-prep', action='store_true', help='先对指定目录运行 paper-tools/paper-prep（OCR/DOI/verify/BibTeX/rename）。')
    parser.add_argument('--dir', default=str(know_layer.PAPERS), help='待处理的论文目录（默认 ResearchLab/papers）。')
    parser.add_argument('--prep-step', default='all', help='paper-prep 阶段：all|ocr|match|verify|report|bibtex|rename。')
    parser.add_argument('--llm-verify', action='store_true', help='在 paper-prep match 阶段启用双通道验证。')
    parser.add_argument('--dry-run', action='store_true', help='rename 阶段仅预览，不重命名文件。')
    parser.add_argument('--ingest-know', action='store_true', help='将 litrev-extract 产出的 derived_v2 灌入 index.sqlite。')
    parser.add_argument('--ocr-dir', help='know ingest 的 OCR Markdown 目录。')
    parser.add_argument('--derived-dir', help='know ingest 的 derived_v2 JSON 目录。')
    parser.add_argument('--doi-map', help='可选 doi_map.json 路径。')
    parser.add_argument('--metadata-dir', help='可选 litrev metadata 目录。')
    parser.add_argument('--project', default='researchlab', help='知识库项目标签。')
    parser.add_argument('--verify-quote', help='针对本地知识库快速核对一条引文/主张。')
    parser.add_argument('--quiet', action='store_true', help='仅输出单行 JSON 摘要。')
    args = parser.parse_args()

    db_path = know_layer.default_db_path()
    kb_dir = Path(os.environ.get('KNOW_KB') or (ROOT / '.know' / 'kb'))

    if args.status:
        print(json.dumps(prep_status(Path(args.dir), db_path=db_path), ensure_ascii=False, indent=None if args.quiet else 2))
        return

    if args.verify_quote:
        result = know_layer.verify_quote(args.verify_quote, db_path=db_path)
        print(json.dumps(result, ensure_ascii=False, indent=None if args.quiet else 2))
        return

    if args.with_prep:
        run_paper_prep(Path(args.dir), step=args.prep_step, llm_verify=args.llm_verify, dry_run=args.dry_run)

    if args.ingest_know:
        if not args.ocr_dir or not args.derived_dir:
            parser.error('--ingest-know 需要同时指定 --ocr-dir 与 --derived-dir。')
        run_know_ingest(args.ocr_dir, args.derived_dir, db_path, kb_dir,
                        doi_map=args.doi_map, metadata_dir=args.metadata_dir, project=args.project)

    stats = know_layer.sync_papers(papers_dir=know_layer.PAPERS, db_path=db_path)
    print(json.dumps(stats, ensure_ascii=False, indent=None if args.quiet else 2))


if __name__ == '__main__':
    main()
