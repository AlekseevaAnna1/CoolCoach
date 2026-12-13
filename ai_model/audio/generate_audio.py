"""Запуск из ai_model: python -m audio.generate_audio --limit 5 / --all."""
import argparse
import time
from .phrases import all_clips
from .fish_tts import synthesize

def main():
    parser=argparse.ArgumentParser()
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--limit',type=int)
    group.add_argument('--all',action='store_true')
    args=parser.parse_args()
    if args.limit is not None and args.limit<1:
        parser.error('--limit должен быть положительным')
    jobs=list(all_clips()); missing=[(p,t) for p,t in jobs if not (p.exists() and p.stat().st_size>0)]
    print(f'Всего: {len(jobs)}; готово: {len(jobs)-len(missing)}; осталось: {len(missing)}')
    if not args.all: missing=missing[:args.limit]
    for i,(path,text) in enumerate(missing,1):
        try:
            data=synthesize(text)
            path.parent.mkdir(parents=True,exist_ok=True)
            tmp=path.with_suffix('.part'); tmp.write_bytes(data); tmp.replace(path)
            print(f'[{i}/{len(missing)}] {path.name}',flush=True)
            time.sleep(1.5)
        except Exception as exc:
            print(f'Остановлено: {exc}. Готовые файлы сохранены; повторный запуск их пропустит.')
            return 1
    return 0

if __name__=='__main__':
    raise SystemExit(main())
