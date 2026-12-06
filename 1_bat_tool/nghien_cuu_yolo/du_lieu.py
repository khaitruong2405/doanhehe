"""Kiểm tra bộ dữ liệu YOLO detection trước khi bắt đầu huấn luyện."""

from collections import Counter
import hashlib
from pathlib import Path

SPLITS = ('train', 'val', 'test')
IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.bmp', '.webp', '.tif', '.tiff'}


def read_config(config):
    import yaml

    try:
        data = yaml.safe_load(config.read_text(encoding='utf-8-sig'))
    except yaml.YAMLError as exc:
        raise ValueError(f'YAML không hợp lệ trong {config}: {exc}') from exc
    if not isinstance(data, dict) or not all(data.get(key) for key in (*SPLITS, 'names')):
        raise ValueError('dataset.yaml cần khai báo train, val, test và names.')
    names = data['names']
    if isinstance(names, dict):
        if set(names) != set(range(len(names))):
            raise ValueError('ID lớp trong names phải là số nguyên liên tiếp từ 0.')
        names = [names[i] for i in range(len(names))]
    if not isinstance(names, list) or not all(isinstance(name, str) and name.strip() for name in names):
        raise ValueError('names phải chứa tên các lớp.')
    if len({name.strip().casefold() for name in names}) != len(names):
        raise ValueError('Tên các lớp trong names bị trùng.')
    if 'nc' in data and data['nc'] != len(names):
        raise ValueError('nc phải bằng số lớp trong names.')
    return data, names


def images_from(source):
    if source.is_dir():
        return sorted(path for path in source.rglob('*') if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS)
    if source.is_file() and source.suffix.lower() == '.txt':
        entries = source.read_text(encoding='utf-8-sig').splitlines()
        return [source.parent / line[2:] if line.startswith('./') else Path(line)
                for line in map(str.strip, entries) if line]
    raise ValueError(f'Không tìm thấy thư mục ảnh hoặc danh sách ảnh: {source}')


def labels_for(image):
    parts = list(image.parts)
    if 'images' in parts:
        parts[len(parts) - 1 - parts[::-1].index('images')] = 'labels'
    return Path(*parts).with_suffix('.txt')


def read_boxes(label, class_count):
    counts = Counter()
    if not label.exists():
        return counts
    for line_number, row in enumerate(label.read_text(encoding='utf-8-sig').splitlines(), 1):
        if not row.strip():
            continue
        try:
            class_id, x, y, width, height = map(float, row.split())
            if not (0 <= class_id < class_count and class_id.is_integer()
                    and 0 <= x <= 1 and 0 <= y <= 1 and 0 < width <= 1 and 0 < height <= 1
                    and x - width / 2 >= -1e-6 and x + width / 2 <= 1 + 1e-6
                    and y - height / 2 >= -1e-6 and y + height / 2 <= 1 + 1e-6):
                raise ValueError()
        except ValueError:
            raise ValueError(f'{label}, dòng {line_number}: cần class_id x y w h và bbox nằm trong ảnh.') from None
        counts[int(class_id)] += 1
    return counts


def check_dataset(config):
    from PIL import Image

    config = config.resolve()
    data, names = read_config(config)
    dataset_root = data.get('path') or '.'
    if not isinstance(dataset_root, str):
        raise ValueError('path trong dataset.yaml phải là đường dẫn.')
    root = (config.parent / dataset_root).resolve()
    summary = {}
    seen = {}
    normalized = dict(data, path=str(root))
    for split in SPLITS:
        sources = data[split] if isinstance(data[split], list) else [data[split]]
        if not all(isinstance(source, str) and source.strip() for source in sources):
            raise ValueError(f'{split}: cần đường dẫn tới thư mục ảnh hoặc danh sách ảnh.')
        paths = [(root / source).resolve() for source in sources]
        normalized[split] = [str(path) for path in paths] if isinstance(data[split], list) else str(paths[0])
        images = [image.resolve() for path in paths for image in images_from(path)]
        if not images:
            raise ValueError(f'Tập {split} chưa có ảnh.')
        boxes = Counter()
        backgrounds = missing_labels = 0
        for image in images:
            if not image.is_file() or image.suffix.lower() not in IMAGE_EXTENSIONS:
                raise ValueError(f'{split}: ảnh không hợp lệ: {image}')
            try:
                with Image.open(image) as sample:
                    sample.verify()
                with image.open('rb') as source:
                    digest = hashlib.file_digest(source, 'sha256').digest()
            except (OSError, SyntaxError) as exc:
                raise ValueError(f'{split}: không đọc được ảnh {image}: {exc}') from exc
            if digest in seen:
                other_split, other_image = seen[digest]
                raise ValueError(f'Ảnh trùng giữa mục {other_split} và {split}: {other_image} / {image}')
            seen[digest] = split, image
            label = labels_for(image)
            counts = read_boxes(label, len(names))
            boxes.update(counts)
            backgrounds += not counts
            missing_labels += not label.is_file()
        if not boxes:
            raise ValueError(f'Tập {split} cần ít nhất một ảnh có nhãn đối tượng.')
        summary[split] = {
            'images': len(images), 'background_images': backgrounds, 'missing_label_files': missing_labels,
            'boxes_by_class': {name: boxes[i] for i, name in enumerate(names)},
        }
    return normalized, summary
