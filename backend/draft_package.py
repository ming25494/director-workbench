"""Portable ZIP packaging for local Jianying drafts, using only the stdlib."""
from __future__ import annotations

from pathlib import Path
import zipfile


INSTALLER = r'''from __future__ import annotations
import json
from pathlib import Path
import shutil
import sys

def main():
    base=Path(__file__).resolve().parent
    candidates=[p.parent for p in base.rglob('draft_content.json')]
    if len(candidates)!=1:raise ValueError('请完整解压草稿 ZIP，再运行此文件')
    source=candidates[0]
    if len(sys.argv)>1:
        parent=Path(sys.argv[1]).expanduser().resolve();parent.mkdir(parents=True,exist_ok=True)
        target=parent/source.name
        if target!=source:
            if target.exists():raise FileExistsError('同名草稿已存在，请先更名或选择其他目录：'+str(target))
            shutil.copytree(source,target)
    else:target=source
    def relocate(value):
        if isinstance(value,dict):return {k:relocate(v) for k,v in value.items()}
        if isinstance(value,list):return [relocate(v) for v in value]
        if isinstance(value,str) and '/materials/' in value.replace(chr(92),'/'):
            media=target/'materials'/value.replace(chr(92),'/').rsplit('/',1)[-1]
            if media.is_file():return str(media)
        return value
    for path in target.glob('*.json'):
        data=relocate(json.loads(path.read_text(encoding='utf-8')))
        if path.name=='draft_meta_info.json':
            data.update(draft_fold_path=str(target),draft_root_path=str(target.parent),draft_name=target.name)
        path.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    print('草稿素材路径已更新：'+str(target))

if __name__=='__main__':main()
'''


def package_draft(draft_dir: Path, archive_path: Path) -> Path:
    draft_dir = Path(draft_dir)
    info = draft_dir / 'draft_info.json'
    content = draft_dir / 'draft_content.json'
    if info.is_file() and not content.is_file():
        content.write_bytes(info.read_bytes())
    if not content.is_file():
        raise RuntimeError('草稿未生成可编辑的 draft_content.json')
    with zipfile.ZipFile(archive_path, 'w', zipfile.ZIP_DEFLATED) as archive:
        for file in draft_dir.rglob('*'):
            if file.is_file():
                archive.write(file, file.relative_to(draft_dir.parent))
        archive.writestr('安装草稿.py', INSTALLER)
        archive.writestr('使用说明.txt', '完整解压后，在当前文件夹运行 python3 安装草稿.py，即可修正素材路径。\n也可运行 python3 安装草稿.py 剪映草稿根目录，将副本安装到指定目录。\n草稿包含原始素材副本；同名目录已存在时会停止，保留现有草稿。\n')
    return archive_path
