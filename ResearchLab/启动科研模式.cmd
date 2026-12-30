@echo off
setlocal
pushd "%~dp0" || exit /b 1
echo [ResearchLab] 正在增量同步本地 papers/ 知识库索引（零 LLM、离线）...
uv run --no-config --offline --no-project --python 3.12 --with-requirements requirements.txt python -B -X utf8 prep_papers.py --sync-only --quiet 2>nul
call opencode .
if errorlevel 1 pause
popd
