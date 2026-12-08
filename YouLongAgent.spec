# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['launcher.py'],
    pathex=[],
    binaries=[],
    datas=[('static', 'static'), ('assets', 'assets')],
    hiddenimports=['flask_cors', 'routes', 'routes.common', 'routes.auth', 'routes.settings',
                   'routes.market', 'routes.monitor', 'routes.stats', 'routes.agent'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # scipy/torch 等重型库项目代码未引用，显式排除以控制 exe 体积。
        # numpy/pandas 已被 ETF 动量轮动模块（data_sources/momentum、
        # services/momentum_*）引用，不能排除，否则打包版动量功能会
        # ModuleNotFoundError。
        'scipy', 'torch', 'torchvision',
        'matplotlib', 'PIL', 'IPython', 'jupyter', 'notebook',
        'wandb', 'tqdm', 'fsspec', 's3fs', 'h5py', 'numba',
        'sklearn', 'statsmodels', 'sympy', 'lxml', 'playwright',
        'tensorflow', 'keras', 'cv2', 'cvxpy', 'seaborn', 'bokeh',
        'plotly', 'pytest',
    ],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='YouLongAgent',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    version='version_info.txt',
)
