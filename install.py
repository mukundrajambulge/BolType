"""Run once with:  python install.py
Copies Lekhani to a "BolType" folder in your user folder, gives it its own Python packages, and adds Desktop and Start menu shortcuts on a new install.
To remove it: quit Lekhani, delete that folder and its shortcuts."""
import fnmatch
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import urllib.request

PACKAGES = ["PySide6-Essentials==6.12.1", "sounddevice==0.5.6", "numpy==2.5.5", "onnxruntime==1.32.0"]
HERE = os.path.dirname(os.path.abspath(__file__))


def models():
    """The small speech models, if they aren't here yet (64 MB from huggingface.co), checked against MANIFEST.json."""
    with open(os.path.join(HERE, "models", "MANIFEST.json"), encoding="utf-8") as f:
        known = json.load(f)
    for code in ("hi", "mr"):
        os.makedirs(os.path.join(HERE, "models", code), exist_ok=True)
        for name in ("frontend.onnx", "encoder.onnx", "decoder.onnx", "shruti.json"):
            path = os.path.join(HERE, "models", code, name)
            if os.path.exists(path):
                continue
            print("Downloading", code, name)
            with urllib.request.urlopen(f"https://huggingface.co/udgamlabs/Shruti-ONNX/resolve/main/{code}/onnx/{name}", timeout=60) as r:
                data = r.read()
            if hashlib.sha256(data).hexdigest() != known[f"{code}/onnx/{name}"]["sha256"]:
                sys.exit(f"{name} is not the expected file. Nothing was installed; try again later.")
            with open(path, "wb") as f:
                f.write(data)
    os.makedirs(os.path.join(HERE, "models", "voices"), exist_ok=True)
    for name, url, inside in (("seg.onnx", "speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2", "sherpa-onnx-pyannote-segmentation-3-0/model.onnx"),
                              ("voice.onnx", "speaker-recongition-models/3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx", "")):
        path = os.path.join(HERE, "models", "voices", name)
        if os.path.exists(path):
            continue
        print("Downloading voices", name)  # 37 MB from github.com
        with urllib.request.urlopen("https://github.com/k2-fsa/sherpa-onnx/releases/download/" + url, timeout=60) as r:
            data = r.read()
        if inside:
            data = tarfile.open(fileobj=io.BytesIO(data)).extractfile(inside).read()
        if hashlib.sha256(data).hexdigest() != known[f"voices/{name}"]["sha256"]:
            sys.exit(f"{name} is not the expected file. Nothing was installed; try again later.")
        with open(path, "wb") as f:
            f.write(data)


def live_words():
    """TinyASR by Telegram hears the words shown while you speak (73 MB from huggingface.co and github.com). Lekhani also works without it."""
    with open(os.path.join(HERE, "models", "MANIFEST.json"), encoding="utf-8") as f:
        known = {name.split("/")[1]: v["sha256"] for name, v in json.load(f).items() if name.startswith("telegram/")}
    os.makedirs(os.path.join(HERE, "models", "telegram"), exist_ok=True)
    for name, sha in known.items():
        path = os.path.join(HERE, "models", "telegram", name)
        if os.path.exists(path):
            continue
        print("Downloading live words", name)
        url = ("https://raw.githubusercontent.com/dkaraush/tinyasr/82df8aaa266baacd80f54f80459028dd24e55b31/web/" if name.endswith(".wasm") else
               "https://huggingface.co/TelegramMessenger/TinyASR/resolve/688bb321efd4609a4ff1378647faba0a6ce4e48e/models/") + name
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                data = r.read()
        except OSError as e:
            print("Skipped:", e)
            continue
        if hashlib.sha256(data).hexdigest() != sha:
            print("Skipped: not the expected file")
            continue
        with open(path, "wb") as f:
            f.write(data)


def slim(packages):
    """Takes away the parts of the packages that Lekhani never uses: about 200 MB of 350."""
    keep = ("Qt6Core.dll", "Qt6Gui.dll", "Qt6Widgets.dll", "Qt6Svg.dll", "Qt6Network.dll", "QtCore.pyd", "QtGui.pyd", "QtWidgets.pyd",
            "pyside6.abi3.dll", "*.py", "msvc*.dll", "vcruntime*.dll", "concrt*.dll", "LICENSE*", "*.txt")
    qt, gone = os.path.join(packages, "PySide6"), []
    for name in os.listdir(qt):
        path = os.path.join(qt, name)
        if name == "plugins":
            gone += [os.path.join(path, n) for n in os.listdir(path) if n not in ("platforms", "styles", "imageformats", "iconengines")]
        elif os.path.isdir(path) and name != "support" or os.path.isfile(path) and not any(fnmatch.fnmatch(name, k) for k in keep):
            gone.append(path)
    native = os.path.join(packages, "transcribe_cpp_native", "_native")
    if os.path.isdir(native):  # the graphics chip isn't used
        gone += [os.path.join(native, n) for n in os.listdir(native) if "vulkan" in n]
    for path in gone:
        if os.path.isdir(path):
            shutil.rmtree(path, ignore_errors=True)
        else:
            try:
                os.remove(path)
            except OSError:  # in use
                pass


def main(target=os.path.join(os.path.expanduser("~"), "BolType"), shortcuts=True):
    updating = os.path.isfile(os.path.join(target, "BolType.py"))
    if os.path.isdir(target) and os.listdir(target) and not updating:
        sys.exit(f"{target} already holds something else. Rename it first.")
    models()
    live_words()
    print("Copying Lekhani to", target)
    for name in ("boltype", "models", "tests", "server"):
        shutil.copytree(os.path.join(HERE, name), os.path.join(target, name), dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("BolType.py", "README.md", "install.py"):
        shutil.copy2(os.path.join(HERE, name), target)
    python = os.path.join(target, ".venv", "Scripts", "python.exe")
    print("Installing its packages (about 100 MB, a few minutes at most)")
    if not os.path.exists(python):
        subprocess.check_call([sys.executable, "-m", "venv", os.path.join(target, ".venv")])
    pip = [python, "-m", "pip", "install", "-q", "--disable-pip-version-check", "--retries", "8"]
    subprocess.check_call(pip + PACKAGES)
    subprocess.check_call(pip + ["--no-deps", "shruti-onnx==0.2.0", "transcribe-cpp==0.6.0", "transcribe-cpp-native==0.6.0"])
    subprocess.check_call([python, os.path.join(target, "tests", "test_core.py")])
    slim(os.path.join(target, ".venv", "Lib", "site-packages"))
    if shortcuts and not updating:
        script = ("$s=New-Object -ComObject WScript.Shell; foreach($d in 'Desktop','Programs'){"
                  "$l=$s.CreateShortcut([IO.Path]::Combine([Environment]::GetFolderPath($d),'Lekhani.lnk'));"
                  "$l.TargetPath=$env:BT_EXE;$l.Arguments='BolType.py';$l.WorkingDirectory=$env:BT_DIR;$l.IconLocation=$env:BT_DIR+'\\BolType.ico';$l.Save()}")
        env = {**os.environ, "BT_EXE": python.replace("python.exe", "pythonw.exe"), "BT_DIR": target, "QT_QPA_PLATFORM": "offscreen"}
        shutil.copy2(os.path.join(target, "boltype", "logo.ico"), os.path.join(target, "BolType.ico"))
        subprocess.check_call(["powershell", "-NoProfile", "-Command", script], env=env)
        print("Done. Start Lekhani from the Desktop or the Start menu.")
    elif shortcuts:
        print("Lekhani is ready. Existing shortcuts are updated when it starts.")


if __name__ == "__main__":
    main()
