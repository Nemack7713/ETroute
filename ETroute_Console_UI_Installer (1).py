#!/usr/bin/env python3
# Apply one UI increment only after its staged Android build succeeds.
import base64
from collections import deque
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import zlib

PAYLOAD = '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'

def run(args, cwd=None):
    result = subprocess.run(args, cwd=cwd, capture_output=True, timeout=30)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors='replace')[-1500:])
    return result.stdout

def sha(data):
    return hashlib.sha256(data).hexdigest()

def write_atomic(path, data, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.etroute-console-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            os.fchmod(stream.fileno(), mode)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)

def main():
    os.environ['GIT_OPTIONAL_LOCKS'] = '0'
    root = Path(run(['git','rev-parse','--show-toplevel']).decode().strip())
    remote = run(['git','remote','get-url','origin'], root).decode().strip()
    if remote not in ('https://github.com/Nemack7713/ETroute.git',
                      'https://github.com/Nemack7713/ETroute',
                      'git@github.com:Nemack7713/ETroute.git'):
        raise RuntimeError('REPOSITORY_MISMATCH')
    payload = json.loads(zlib.decompress(base64.b64decode(PAYLOAD)))
    updates = {name:base64.b64decode(value) for name,value in payload['files'].items()}
    originals = {}
    for name, content in updates.items():
        path = root/name
        if path.resolve() != path.absolute(): raise RuntimeError('SYMLINK:'+name)
        before = path.read_bytes() if path.exists() else None
        originals[name] = before
        if before == content: continue
        expected = payload['guards'].get(name)
        if (expected is None and before is not None) or (expected is not None and
                (before is None or sha(before) != expected)):
            raise RuntimeError('SOURCE_REVIEW_NEEDED:'+name)
    if all(originals[n] == data for n,data in updates.items()):
        print('UI_PATCH=ALREADY_APPLIED')
        return
    tools = Path.home()/'.local/share/etumax-tools'
    sdk = tools/'android-sdk'
    gradle = tools/'gradle-8.13/bin/gradle'
    java = Path('/usr/local/sdkman/candidates/java/21.0.13.0+2-ms')
    for file in (gradle, java/'bin/java', sdk/'platforms/android-36/android.jar'):
        if not file.is_file(): raise RuntimeError('TOOL_MISSING:'+str(file))
    stage = Path(tempfile.mkdtemp(prefix='etroute-console-build-'))
    snapshots = {}
    names = run(['git','ls-files','-z'], root).decode().split('\0')
    for name in names:
        if not name: continue
        p = Path(name)
        if p.parts[0] not in ('android','device-validator','native','gradle','buildSrc') and name not in (
                'settings.gradle.kts','settings.gradle','build.gradle.kts','build.gradle','gradle.properties'):
            continue
        if any(part in ('build','.cxx','.gradle') for part in p.parts): continue
        source = root/name
        if source.resolve() != source.absolute(): raise RuntimeError('SYMLINK:'+name)
        if not source.is_file(): raise RuntimeError('SOURCE_MISSING:'+name)
        content = source.read_bytes()
        snapshots[name] = sha(content)
        target = stage/name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    for name, content in updates.items():
        path=stage/name; path.parent.mkdir(parents=True, exist_ok=True);path.write_bytes(content)
    env=dict(os.environ, JAVA_HOME=str(java), ANDROID_HOME=str(sdk), ANDROID_SDK_ROOT=str(sdk))
    env['PATH']=str(java/'bin')+os.pathsep+env.get('PATH','')
    log=stage/'console-build.log'
    print('UI_BASELINE=PASS',flush=True)
    print('BUILD_LOG='+str(log),flush=True)
    print('STAGED_ANDROID_BUILD=RUNNING',flush=True)
    with log.open('w') as output:
        process=subprocess.Popen(['bash',str(gradle),':device-validator:assembleDebug',
            '--no-daemon','--console=plain','--max-workers=2','--stacktrace'],
            cwd=stage,env=env,stdout=output,stderr=subprocess.STDOUT)
        while True:
            try:
                code=process.wait(timeout=10);break
            except subprocess.TimeoutExpired:
                print('.',end='',flush=True)
    print('\nGRADLE_RC='+str(code))
    if code:
        with log.open(errors='replace') as stream: print(''.join(deque(stream,maxlen=45)))
        raise RuntimeError('BUILD_FAILED; project sources unchanged')
    apk=stage/'device-validator/build/outputs/apk/debug/device-validator-debug.apk'
    if not apk.is_file(): raise RuntimeError('STAGED_APK_MISSING')
    for name,digest in snapshots.items():
        path=root/name
        if path.resolve()!=path.absolute() or not path.is_file() or sha(path.read_bytes())!=digest:
            raise RuntimeError('SOURCE_CHANGED_DURING_BUILD:'+name)
    for name,before in originals.items():
        path=root/name
        if path.resolve()!=path.absolute() or (path.read_bytes() if path.exists() else None)!=before:
            raise RuntimeError('SOURCE_CHANGED_DURING_BUILD:'+name)
    backup=stage/'originals'
    modes={}
    for name,before in originals.items():
        modes[name]=(root/name).stat().st_mode & 0o777 if before is not None else 0o644
        if before is not None:
            p=backup/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(before)
    applied=[]
    try:
        for name,content in updates.items():
            if originals[name]!=content:
                write_atomic(root/name,content,modes[name]);applied.append(name)
    except Exception:
        for name in reversed(applied):
            if originals[name] is None: (root/name).unlink()
            else: write_atomic(root/name, originals[name],modes[name])
        raise
    print('UI_PATCH=APPLIED')
    print('SOURCE_FILES_UPDATED='+str(len(applied)))
    print('BACKUP='+str(backup))
    # Copy the staged APK under a distinct name; retain the prior debug APK.
    destination=root/'device-validator/build/outputs/apk/debug/ETroute-Console-debug.apk'
    write_atomic(destination,apk.read_bytes())
    print('APK='+str(destination))
    print('APK_SHA256='+sha(destination.read_bytes()))
    print('NEXT=INSTALL_AND_DEVICE_VALIDATION')

try:
    main()
except Exception as error:
    print('UI_INSTALLER=STOPPED:'+str(error))
finally:
    print('REMOTE_WRITES=NONE')
    print('TERMINAL_ALIVE=PASS')
