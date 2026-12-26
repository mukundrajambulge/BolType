import sys


def self_test(sound, report):
    """BolType.exe --self-test speech.wav report.txt: checks that this build can load its models and find a microphone."""
    import sounddevice
    from shruti_onnx import read_audio
    from boltype.engine import Engine
    text, language = Engine().transcribe(read_audio(sound))
    with open(report, "w", encoding="utf-8") as f:
        f.write(f"{language}: {text}\nmicrophone: {sounddevice.query_devices(kind='input')['name']}\n")


if len(sys.argv) == 4 and sys.argv[1] == "--self-test":
    self_test(*sys.argv[2:])
else:
    from boltype.app import main
    sys.exit(main())
