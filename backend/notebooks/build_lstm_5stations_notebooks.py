"""Build standalone five-station Colab notebooks from the shared data helpers."""
from __future__ import annotations

import json
from pathlib import Path
import zipfile

try:
    from .build_lstm_2stations_notebooks import (
        PREPROCESS, TRAINING, PREPROCESS_HELPERS_BODY, TRAINING_DATA_HELPERS_BODY,
        cell, data_contract_source,
    )
except ImportError:
    from build_lstm_2stations_notebooks import (
        PREPROCESS, TRAINING, PREPROCESS_HELPERS_BODY, TRAINING_DATA_HELPERS_BODY,
        cell, data_contract_source,
    )

STATIONS = ["TAN_CHAU", "CHAU_DOC", "VAM_NAO", "MY_THUAN", "CAN_THO"]
PREPROCESS_HELPERS = data_contract_source(STATIONS) + PREPROCESS_HELPERS_BODY
TRAINING_DATA_HELPERS = data_contract_source(STATIONS) + TRAINING_DATA_HELPERS_BODY

PREPROCESS_FIVE = [
    cell("markdown", """
    # Tiền xử lý CSV mực nước năm trạm

    Upload năm CSV riêng, một CSV chứa cả năm trạm hoặc hai CSV gộp của bộ hai trạm
    và bộ ba trạm vừa tải. Chạy các ô theo thứ tự để tải về `preprocessed_5stations.zip`.

    Thứ tự cố định là TAN_CHAU, CHAU_DOC, VAM_NAO, MY_THUAN, CAN_THO. Mỗi mẫu gồm
    72 giờ lịch sử `[288,5]` và 24 giờ mục tiêu `[96,5]` ở bước 15 phút.
    Khoảng mô hình mặc định là giao thời gian của cả năm trạm. CSV Tân Châu từ năm
    2010 được giữ đầy đủ trong hồ sơ nguồn, phần trước khoảng giao được ghi nhận
    trong báo cáo chất lượng.

    Cửa sổ cần đủ quan trắc cả năm trạm và nằm trọn trong một tập thời gian.
    Các ô mã được lưu ở trạng thái chưa chạy.
    """),
    cell("code", """
    import io, json, hashlib, re, unicodedata, zipfile
    from pathlib import Path
    from datetime import datetime, timezone
    import numpy as np
    import pandas as pd
    import matplotlib.pyplot as plt
    try:
        from IPython.display import display
    except ImportError:
        display = print

    try:
        from google.colab import files
        IN_COLAB = True
    except ImportError:
        files = None
        IN_COLAB = False
    WORK = Path('/content/lstm5_preprocess') if IN_COLAB else Path.cwd() / 'lstm5_preprocess'
    WORK.mkdir(parents=True, exist_ok=True)
    print('Thư mục đầu ra', WORK)
    """),
    cell("markdown", """
    ## Cấu hình dữ liệu và mốc chia tập

    Các CSV MRC đã tải dùng mét và có UTC rõ ràng. Với CSV ghi giờ địa phương
    không có offset, đặt `NAIVE_TIMESTAMP_TIMEZONE='Asia/Ho_Chi_Minh'` theo nguồn.

    Mặc định train trước 01/01/2024 UTC, validation trong năm 2024, test từ
    01/01/2025 UTC đến cuối khoảng giao. Có thể sửa hai mốc hoặc chọn
    `SPLIT_MODE='ratios'` để chia 70/15/15 trên khoảng giao. So sánh với GNN cần
    thống nhất mốc chia tập và mẫu kiểm tra của cả hai mô hình.

    Khoảng QC từ −5 đến 6 m có thể chỉnh theo hồ sơ từng trạm. Scaler học từ
    quan trắc thuộc train. Vàm Nao trong bộ vừa tải kết thúc 04/09/2026 UTC.
    """),
    cell("code", """
    CONFIG = {
        'STATION_ORDER': ['TAN_CHAU', 'CHAU_DOC', 'VAM_NAO', 'MY_THUAN', 'CAN_THO'],
        'INPUT_UNIT': 'm',
        'NAIVE_TIMESTAMP_TIMEZONE': 'UTC',
        'STEP_MINUTES': 15,
        'HISTORY_HOURS': 72,
        'FORECAST_HOURS': 24,
        'TIME_RANGE_MODE': 'intersection',
        'SPLIT_MODE': 'dates',
        'TRAIN_END_UTC': '2024-01-01T00:00:00Z',
        'VALIDATION_END_UTC': '2025-01-01T00:00:00Z',
        'SPLIT_RATIOS': [0.70, 0.15, 0.15],
        'RESEARCH_RANGE_M': {
            'TAN_CHAU': [-5.0, 6.0], 'CHAU_DOC': [-5.0, 6.0],
            'VAM_NAO': [-5.0, 6.0], 'MY_THUAN': [-5.0, 6.0], 'CAN_THO': [-5.0, 6.0],
        },
        'DUPLICATE_TOLERANCE_M': 1e-6,
        'INCLUDE_RAW_CSV_IN_EXPORT': True,
    }
    # Ngoài Colab, điền các đường dẫn CSV tại đây.
    LOCAL_CSV_PATHS = []
    print(json.dumps(CONFIG, ensure_ascii=False, indent=2))
    """),
    cell("markdown", """
    ## Tải CSV lên

    Trên Colab chọn đồng thời năm CSV từng trạm hoặc hai CSV gộp sau khi giải nén.
    Hai tệp gộp có tên `water_levels_2stations_20180425_20261120.csv` và
    `water_levels_3stations_20100816_20261121.csv`.

    Các cột cần có gồm `timestamp` hoặc `timestamp_epoch_ms`, `station_code`
    hoặc `station_name`, và `water_level`. Nhận tên có dấu, tên TanChau,
    ChauDoc, VamNao, MyThuan, CanTho và mã chuẩn của năm trạm.
    """),
    cell("code", """
    if IN_COLAB:
        uploaded = files.upload()
        INPUT_BYTES = {Path(name).name: content for name, content in uploaded.items()
                       if name.lower().endswith('.csv')}
    else:
        paths = [Path(path) for path in LOCAL_CSV_PATHS]
        if len({path.name for path in paths}) != len(paths):
            raise ValueError('Các CSV đầu vào cần có tên tệp riêng biệt.')
        INPUT_BYTES = {path.name: path.read_bytes() for path in paths}
    if not INPUT_BYTES:
        raise ValueError('Upload CSV có dữ liệu của đủ năm trạm.')
    # Giữ CSV gốc trong INPUT_BYTES, chỉ nạp các cột cần thiết vào RAM.
    accepted_columns = {
        'station_code', 'station_name', 'station', 'tram', 'water_level', 'water_level_m',
        'muc_nuoc', 'level', 'value', 'timestamp_epoch_ms', 'timestamp', 'observed_at',
        'datetime', 'date_time', 'time', 'observed_value_present',
    }
    def keep_input_column(name):
        normalized = str(name).strip().casefold().replace(' ', '_')
        return normalized in accepted_columns
    FRAMES = {name: pd.read_csv(io.BytesIO(content), encoding='utf-8-sig', usecols=keep_input_column)
              for name, content in INPUT_BYTES.items()}
    SOURCE_FILES = [{'file': name, 'bytes': len(content), 'sha256': hashlib.sha256(content).hexdigest()}
                    for name, content in INPUT_BYTES.items()]
    display(pd.DataFrame(SOURCE_FILES))
    for name, frame in FRAMES.items():
        print(name, frame.shape)
        display(frame.head(3))
    """),
    cell("markdown", """
    ## Kiểm tra chất lượng và đồng bộ năm trạm

    Timestamp nguồn được đối chiếu với cột epoch milliseconds. Nhãn trạm mâu thuẫn,
    giá trị thiếu, ngoài QC và các khóa thời gian trùng nhưng khác giá trị được
    gắn cờ trong hồ sơ kiểm tra. Các mốc ngoài lưới được giữ trong hồ sơ nguồn.

    Timeline 15 phút biểu diễn khoảng thiếu bằng NaN và mask quan trắc. Chọn cửa
    sổ đủ 72 giờ đầu vào cộng 24 giờ đầu ra ở cả năm trạm. Các nhãn mục tiêu nằm
    trong tập thời gian tương ứng. Báo cáo ghi rõ khoảng giao và số cửa sổ từng tập.
    """),
    cell("code", PREPROCESS_HELPERS),
    PREPROCESS[8],
    cell("code", """
    recent = GRID.loc[GRID.index >= GRID.index.max() - pd.Timedelta(days=7)]
    fig, axes = plt.subplots(len(CONFIG['STATION_ORDER']), 1, figsize=(13, 12), sharex=True)
    for column, code in enumerate(CONFIG['STATION_ORDER']):
        axes[column].plot(recent.index.tz_convert('Asia/Ho_Chi_Minh'), recent[code], lw=0.8)
        axes[column].set_ylabel(f'{code} (m)')
        axes[column].grid(alpha=0.25)
    axes[-1].set_xlabel('Giờ Việt Nam UTC+7')
    fig.suptitle('Quan trắc năm trạm trong bảy ngày cuối')
    fig.tight_layout()
    plt.show()
    """),
    PREPROCESS[10],
    cell("code", """
    EXPORT = WORK / 'preprocessed_5stations'
    EXPORT.mkdir(exist_ok=True)
    np.savez_compressed(EXPORT / DATA_NPZ_NAME, **DATA)
    OBSERVATION_AUDIT.to_csv(EXPORT / 'observation_audit.csv.gz', index=False)
    grid_output = GRID.reset_index(names='timestamp_utc')
    for column, code in enumerate(CONFIG['STATION_ORDER']):
        grid_output[f'observed_{code}'] = DATA['observed'][:, column]
    grid_output.to_csv(EXPORT / 'water_levels_grid.csv.gz', index=False)
    (EXPORT / 'quality_report.json').write_text(json.dumps(QUALITY, ensure_ascii=False, indent=2), encoding='utf-8')
    (EXPORT / 'preprocess_config.json').write_text(json.dumps(CONFIG, ensure_ascii=False, indent=2), encoding='utf-8')
    scaler = {'station_order': CONFIG['STATION_ORDER'], 'mean_m': DATA['train_mean'].tolist(),
              'scale_m': DATA['train_scale'].tolist(), 'fit_partition': 'train_observed_only'}
    (EXPORT / 'scaler.json').write_text(json.dumps(scaler, indent=2), encoding='utf-8')
    expected_names = [DATA_NPZ_NAME, 'observation_audit.csv.gz', 'water_levels_grid.csv.gz',
                      'quality_report.json', 'preprocess_config.json', 'scaler.json']
    if CONFIG['INCLUDE_RAW_CSV_IN_EXPORT']:
        (EXPORT / 'raw').mkdir(exist_ok=True)
        for name, content in INPUT_BYTES.items():
            (EXPORT / 'raw' / name).write_bytes(content)
            expected_names.append(f'raw/{name}')
    inventory = {}
    for name in expected_names:
        content = (EXPORT / name).read_bytes()
        inventory[name] = {'bytes': len(content), 'sha256': hashlib.sha256(content).hexdigest()}
    station_count = len(CONFIG['STATION_ORDER'])
    manifest = {'schema_version': DATA_SCHEMA, 'created_at_utc': datetime.now(timezone.utc).isoformat(),
        'station_order': CONFIG['STATION_ORDER'], 'unit': 'm', 'timezone': 'UTC',
        'input_shape': [int(DATA['input_steps']), station_count],
        'target_shape': [int(DATA['output_steps']), station_count],
        'step_minutes': int(DATA['step_minutes']), 'grid_steps': len(DATA['levels_m']),
        'source_files': SOURCE_FILES, 'valid_windows': QUALITY['valid_windows'],
        'model_period_utc': {'start': QUALITY['start_utc'], 'end': QUALITY['end_utc']},
        'train_end_exclusive_utc': QUALITY['train_end_exclusive_utc'],
        'validation_end_exclusive_utc': QUALITY['validation_end_exclusive_utc'],
        'vertical_datum_verified': False, 'source_observations_interpolated': 0, 'files': inventory}
    (EXPORT / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    PACKAGE = WORK / 'preprocessed_5stations.zip'
    with zipfile.ZipFile(PACKAGE, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for name in expected_names + ['manifest.json']:
            archive.write(EXPORT / name, name)
    with zipfile.ZipFile(PACKAGE) as archive:
        assert archive.testzip() is None
    print('Đã xuất', PACKAGE, '| số cửa sổ', QUALITY['valid_windows'])
    if IN_COLAB:
        files.download(str(PACKAGE))
    """),
    cell("markdown", """
    Mở notebook `02_train_lstm_5stations.ipynb` và upload `preprocessed_5stations.zip`.
    Gói dữ liệu kèm cấu hình, scaler, mask và checksum phục vụ tái lập thực nghiệm.
    """),
]

TRAINING_FIVE = [
    cell("markdown", """
    # Huấn luyện LSTM dự báo mực nước năm trạm

    Upload `preprocessed_5stations.zip` từ notebook 01. Mô hình dùng lịch sử 72 giờ
    của năm trạm để dự báo trực tiếp 24 giờ của cả năm trạm. Kiến trúc gồm LSTM 64,
    LSTM 32, Dense 64 và đầu ra 480 giá trị chuyển thành `[96,5]`.

    Các ô mã được lưu chưa chạy. Đặt `RUN_TRAINING=True` trong ô cấu hình để bắt đầu
    huấn luyện, bật T4 GPU trên Colab rồi chạy các ô từ đầu. Khi giá trị là False,
    notebook kiểm tra dữ liệu và bỏ qua phần fit, đánh giá và xuất trọng số.

    Đầu ra Châu Đốc và Cần Thơ được chọn theo mã trạm khi ghép mô phỏng tuyến hiện
    tại. Việc huấn luyện năm đầu ra phục vụ đánh giá dự báo đa trạm.
    """),
    cell("code", """
    import json, hashlib, zipfile, stat, platform, time
    from pathlib import Path, PurePosixPath
    from datetime import datetime, timezone
    import numpy as np
    import pandas as pd
    try:
        from IPython.display import display
    except ImportError:
        display = print

    RUN_TRAINING = False
    REQUIRE_GPU = True
    SEED = 20261120
    BATCH_SIZE = 128
    MAX_EPOCHS = 100
    LEARNING_RATE = 1e-3
    TRAIN_STRIDE = 4
    EARLY_STOP_PATIENCE = 12
    LOCAL_PREPROCESSED_ZIP = ''
    try:
        from google.colab import files
        IN_COLAB = True
    except ImportError:
        files = None
        IN_COLAB = False
    WORK = Path('/content/lstm5_training') if IN_COLAB else Path.cwd() / 'lstm5_training'
    WORK.mkdir(parents=True, exist_ok=True)
    print('RUN_TRAINING', RUN_TRAINING)
    """),
    cell("markdown", """
    ## Tải gói đã xử lý và kiểm tra hợp đồng dữ liệu

    Chọn đúng một `preprocessed_5stations.zip`. Bộ đọc kiểm tra SHA256, năm mã
    trạm, kích thước dữ liệu, mask quan trắc, scaler train và ranh giới cửa sổ.
    Khoảng dự báo validation và test được lấy thưa để các nhãn mục tiêu giữa
    những lần phát hành dự báo không chồng nhau.
    """),
    cell("code", TRAINING_DATA_HELPERS),
    cell("code", """
    if IN_COLAB:
        uploaded = files.upload()
        candidates = [(Path(name).name, content) for name, content in uploaded.items()
                      if name.lower().endswith('.zip')]
        if len(candidates) != 1:
            raise ValueError('Upload đúng một preprocessed_5stations.zip từ notebook 01.')
        name, content = candidates[0]
        INPUT_ZIP = WORK / name
        INPUT_ZIP.write_bytes(content)
    else:
        INPUT_ZIP = Path(LOCAL_PREPROCESSED_ZIP)
        if not LOCAL_PREPROCESSED_ZIP or not INPUT_ZIP.is_file():
            raise ValueError('Điền LOCAL_PREPROCESSED_ZIP.')
    DATA, SOURCE_MANIFEST = load_processed_bundle(INPUT_ZIP, WORK / 'input')
    H, F, STEP = int(DATA['input_steps']), int(DATA['output_steps']), int(DATA['step_minutes'])
    STATIONS = DATA['station_codes'].tolist()
    N_STATIONS = len(STATIONS)
    print('Dữ liệu hợp lệ', DATA['levels_m'].shape, '| X', (H, N_STATIONS), '| y', (F, N_STATIONS))
    display(pd.DataFrame({'station': STATIONS, 'train_mean_m': DATA['train_mean'], 'train_std_m': DATA['train_scale']}))
    display(pd.DataFrame([{'split': split, 'complete_windows': len(DATA[f'{split}_window_start'])}
                          for split in ['train', 'validation', 'test']]))
    """),
    TRAINING[5],
    TRAINING[6],
    cell("code", """
    def make_tf_dataset(starts, training=False):
        normalized = (DATA['levels_m'] - DATA['train_mean']) / DATA['train_scale']
        tensor = tf.constant(normalized, dtype=tf.float32)
        ds = tf.data.Dataset.from_tensor_slices(np.asarray(starts, dtype=np.int64))
        if training:
            ds = ds.shuffle(min(len(starts), 10000), seed=SEED, reshuffle_each_iteration=True)
        def select_window(start):
            x = tf.gather(tensor, tf.range(start, start + H))
            y = tf.gather(tensor, tf.range(start + H, start + H + F))
            return tf.ensure_shape(x, (H, N_STATIONS)), tf.ensure_shape(y, (F, N_STATIONS))
        return ds.map(select_window, num_parallel_calls=tf.data.AUTOTUNE).batch(BATCH_SIZE).prefetch(tf.data.AUTOTUNE)

    def build_lstm_model():
        model = tf.keras.Sequential([
            tf.keras.layers.Input(shape=(H, N_STATIONS)),
            tf.keras.layers.LSTM(64, return_sequences=True),
            tf.keras.layers.Dropout(0.1),
            tf.keras.layers.LSTM(32),
            tf.keras.layers.Dense(64, activation='relu'),
            tf.keras.layers.Dropout(0.1),
            tf.keras.layers.Dense(F * N_STATIONS),
            tf.keras.layers.Reshape((F, N_STATIONS)),
        ], name='lstm_water_5stations_stacked')
        model.compile(optimizer=tf.keras.optimizers.Adam(learning_rate=LEARNING_RATE, clipnorm=1.0),
                      loss='mse', metrics=['mae'])
        return model
    """),
    cell("markdown", """
    ## Huấn luyện khi bật RUN_TRAINING

    Giữ nguyên hai lớp LSTM 64 và 32 cùng dropout 0.1 của mô hình hai trạm.
    Train lấy một trong mỗi bốn cửa sổ hợp lệ theo cấu hình. Validation và test
    lấy thưa ít nhất bằng chiều dài dự báo. Checkpoint tốt nhất dựa trên val_loss,
    sau đó đánh giá một lần trên test với Persistence và Seasonal24h.
    """),
    cell("code", """
    TRAINING_STATE = None
    if RUN_TRAINING:
        if not isinstance(TRAIN_STRIDE, int) or TRAIN_STRIDE < 1 or BATCH_SIZE < 1 or MAX_EPOCHS < 1:
            raise ValueError('Stride, batch và epochs phải dương.')
        TRAIN_STARTS = DATA['train_window_start'][::TRAIN_STRIDE]
        VALIDATION_STARTS = DATA['validation_window_start'][::F]
        TEST_STARTS = DATA['test_window_start'][::F]
        train_ds = make_tf_dataset(TRAIN_STARTS, training=True)
        validation_ds = make_tf_dataset(VALIDATION_STARTS)
        model = build_lstm_model()
        model.summary()
        RUN_DIR = WORK / 'runs' / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S_%fZ')
        RUN_DIR.mkdir(parents=True, exist_ok=False)
        BEST_PATH = RUN_DIR / 'best_lstm_5stations_stacked.keras'
        callbacks = [
            tf.keras.callbacks.ModelCheckpoint(str(BEST_PATH), monitor='val_loss', save_best_only=True),
            tf.keras.callbacks.EarlyStopping(monitor='val_loss', patience=EARLY_STOP_PATIENCE, restore_best_weights=True),
            tf.keras.callbacks.ReduceLROnPlateau(monitor='val_loss', factor=.5, patience=5, min_lr=1e-5),
            tf.keras.callbacks.CSVLogger(str(RUN_DIR / 'training_history.csv')),
            tf.keras.callbacks.TerminateOnNaN(),
        ]
        started = time.perf_counter()
        history = model.fit(train_ds, validation_data=validation_ds, epochs=MAX_EPOCHS, callbacks=callbacks, verbose=1)
        if not BEST_PATH.is_file() or not np.isfinite(history.history.get('val_loss', [])).any():
            raise RuntimeError('Kiểm tra dữ liệu và loss vì lượt chạy chưa có checkpoint hợp lệ.')
        model = tf.keras.models.load_model(BEST_PATH)
        TRAINING_STATE = {'model': model, 'history': history.history,
            'seconds': time.perf_counter() - started, 'best_path': BEST_PATH,
            'train_windows_used': len(TRAIN_STARTS), 'validation_windows_used': len(VALIDATION_STARTS)}
    else:
        print('Đặt RUN_TRAINING=True ở ô cấu hình rồi chạy các ô từ đầu để huấn luyện.')
    """),
    TRAINING[10],
    cell("code", """
    if EVALUATION_STATE is not None:
        import matplotlib.pyplot as plt
        timestamps = pd.to_datetime(DATA['timestamps_utc_ns'][EVALUATION_STATE['target_index'][0]], utc=True).tz_convert('Asia/Ho_Chi_Minh')
        fig, axes = plt.subplots(N_STATIONS, 1, figsize=(13, 12), sharex=True)
        for column, station in enumerate(STATIONS):
            axes[column].plot(timestamps, EVALUATION_STATE['actual'][0, :, column], label='Quan trắc')
            axes[column].plot(timestamps, EVALUATION_STATE['predicted'][0, :, column], label='LSTM')
            axes[column].set_ylabel(station + ' (m)')
            axes[column].grid(alpha=.25)
            axes[column].legend()
        axes[-1].set_xlabel('Giờ Việt Nam UTC+7')
        fig.suptitle('Dự báo năm trạm trên cửa sổ test đầu tiên')
        fig.tight_layout()
        plt.show()
    """),
    cell("markdown", """
    ## Xuất model và hồ sơ thực nghiệm

    Gói `lstm_5stations_stacked_model.zip` gồm checkpoint Keras, cấu trúc mạng,
    scaler, thứ tự trạm, dự báo test, MAE, RMSE, R² từng trạm và từng hạn dự báo,
    lịch sử loss cùng manifest có SHA256. Schema riêng `lstm5_stacked_model_v1`
    mô tả mạng 64/32 để bộ đọc trong ứng dụng tích hợp đúng kiến trúc.

    Để nối với mô phỏng Châu Đốc đến Cần Thơ, bộ đọc lấy hai đầu ra theo mã
    CHAU_DOC và CAN_THO, sau đó áp dụng nội suy dọc tuyến. Đánh giá sai số giữa
    tuyến cần quan trắc độc lập. Đầu ra dự báo giữ mốc nguồn từng trạm. Khi ghép
    đáy Hòn Dấu trên tuyến hiện tại, đối chiếu mốc Châu Đốc và Cần Thơ. Đánh giá
    cao độ tuyệt đối tại Vàm Nao cần bổ sung hồ sơ mốc của trạm này.
    """),
    cell("code", """
    if TRAINING_STATE is not None and EVALUATION_STATE is not None:
        package_files = ['best_lstm_5stations_stacked.keras', 'training_history.csv', 'test_metrics.csv', 'test_predictions.npz']
        scaler = {'station_order': STATIONS, 'mean_m': DATA['train_mean'].tolist(),
                  'scale_m': DATA['train_scale'].tolist(), 'fit_partition': 'train_observed_only'}
        (RUN_DIR / 'scaler.json').write_text(json.dumps(scaler, indent=2), encoding='utf-8')
        (RUN_DIR / 'station_mapping.json').write_text(json.dumps({code: i for i, code in enumerate(STATIONS)}, indent=2), encoding='utf-8')
        (RUN_DIR / 'model_architecture.json').write_text(TRAINING_STATE['model'].to_json(), encoding='utf-8')
        (RUN_DIR / 'source_data_manifest.json').write_text(json.dumps(SOURCE_MANIFEST, ensure_ascii=False, indent=2), encoding='utf-8')
        package_files += ['scaler.json', 'station_mapping.json', 'model_architecture.json', 'source_data_manifest.json']
        contract = {'schema_version': 'lstm5_stacked_model_v1', 'station_order': STATIONS, 'unit': 'm',
            'input_shape': [H, N_STATIONS], 'output_shape': [F, N_STATIONS], 'step_minutes': STEP,
            'architecture': 'stacked_lstm_64_32_dense64', 'simulation_route_station_order': ['CHAU_DOC', 'CAN_THO'],
            'tensorflow_version': tf.__version__, 'python_version': platform.python_version(), 'seed': SEED,
            'max_epochs': MAX_EPOCHS, 'epochs_completed': len(TRAINING_STATE['history']['loss']),
            'best_epoch_1based': int(np.argmin(TRAINING_STATE['history']['val_loss'])) + 1,
            'learning_rate_initial': LEARNING_RATE, 'batch_size': BATCH_SIZE, 'train_stride': TRAIN_STRIDE,
            'train_windows_used': TRAINING_STATE['train_windows_used'],
            'validation_windows_used': TRAINING_STATE['validation_windows_used'], 'test_windows': EVALUATION_STATE['test_windows'],
            'training_seconds': TRAINING_STATE['seconds'], 'source_preprocessed_zip_sha256': file_sha256(INPUT_ZIP),
            'created_at_utc': datetime.now(timezone.utc).isoformat(), 'vertical_datum_verified': False,
            'files': {name: {'bytes': (RUN_DIR / name).stat().st_size, 'sha256': file_sha256(RUN_DIR / name)} for name in package_files}}
        (RUN_DIR / 'model_manifest.json').write_text(json.dumps(contract, ensure_ascii=False, indent=2), encoding='utf-8')
        MODEL_ZIP = RUN_DIR / 'lstm_5stations_stacked_model.zip'
        with zipfile.ZipFile(MODEL_ZIP, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            for name in package_files + ['model_manifest.json']:
                archive.write(RUN_DIR / name, name)
        with zipfile.ZipFile(MODEL_ZIP) as archive:
            assert archive.testzip() is None
        print('Đã xuất', MODEL_ZIP)
        if IN_COLAB:
            files.download(str(MODEL_ZIP))
    else:
        print('Huấn luyện và đánh giá test thành công sẽ tạo gói model tại ô này.')
    """),
]


def build():
    root = Path(__file__).resolve().parent
    output = root.parents[1] / "outputs" / "lstm_5stations_notebooks_20261121"
    output.mkdir(parents=True, exist_ok=True)
    names = []
    for name, cells, gpu in [
        ("01_preprocess_5stations_csv.ipynb", PREPROCESS_FIVE, False),
        ("02_train_lstm_5stations.ipynb", TRAINING_FIVE, True),
    ]:
        metadata = {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                    "language_info": {"name": "python"}, "colab": {"name": name, "provenance": []}}
        if gpu:
            metadata["accelerator"] = "GPU"
        content = json.dumps({"nbformat": 4, "nbformat_minor": 5, "metadata": metadata, "cells": cells},
                             ensure_ascii=False, indent=2) + "\n"
        for folder in (root, output):
            (folder / name).write_text(content, encoding="utf-8")
        names.append(name)
        print(name, len(cells), "cells; all unexecuted")
    readme = "README_LSTM_5STATIONS_VI.md"
    (output / readme).write_bytes((root / readme).read_bytes())
    with zipfile.ZipFile(output.with_suffix(".zip"), "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in names + [readme]:
            archive.write(output / name, name)


if __name__ == "__main__":
    build()
