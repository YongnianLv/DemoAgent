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
        # 本环境装有 numpy/pandas/scipy/torch 等重型库（项目代码均未引用），
        # 显式排除，避免被打进 exe 导致体积膨胀（330MB -> ~15MB）
        'numpy', 'pandas', 'scipy', 'torch', 'torchvision',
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
