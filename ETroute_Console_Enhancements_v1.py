#!/usr/bin/env python3
"""ETroute console: test progress, saved-report recovery, and document export."""
import base64
from collections import deque
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import zlib

PAYLOAD = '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'

def sha(data):
    return hashlib.sha256(data).hexdigest()

def run(args, cwd=None, env=None):
    result = subprocess.run(args, cwd=cwd, env=env, capture_output=True, timeout=60)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors='replace')[-2000:])
    return result.stdout

def atomic(path, data, mode=0o644):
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
        if os.path.exists(temporary):
            os.unlink(temporary)

def main():
    os.environ['GIT_OPTIONAL_LOCKS'] = '0'
    root = Path(run(['git','rev-parse','--show-toplevel']).decode().strip())
    remote = run(['git','remote','get-url','origin'],root).decode().strip()
    if remote not in ('https://github.com/Nemack7713/ETroute',
                      'https://github.com/Nemack7713/ETroute.git',
                      'git@github.com:Nemack7713/ETroute.git'):
        raise RuntimeError('REPOSITORY_MISMATCH')
    package = json.loads(zlib.decompress(base64.b64decode(PAYLOAD)))
    updates = {k:base64.b64decode(v) for k,v in package['files'].items()}
    originals = {}
    for name, content in updates.items():
        path=root/name
        if path.resolve()!=path.absolute() or not path.is_file():
            raise RuntimeError('SOURCE_MISSING_OR_SYMLINK:'+name)
        before=path.read_bytes()
        if before!=content and sha(before)!=package['guards'][name]:
            raise RuntimeError('SOURCE_BASELINE_MISMATCH:'+name+'; no files changed')
        originals[name]=before
    print('CONSOLE_BASELINE=PASS',flush=True)
    if '--check' in sys.argv:
        print('SOURCE_WRITES=NONE')
        return

    toolroot=Path.home()/'.local/share/etumax-tools'
    sdk=toolroot/'android-sdk'
    gradle=toolroot/'gradle-8.13/bin/gradle'
    java=Path('/usr/local/sdkman/candidates/java/21.0.13.0+2-ms')
    aapt=sdk/'build-tools/35.0.0/aapt'
    for path in (gradle,java/'bin/java',aapt):
        if not path.is_file(): raise RuntimeError('TOOL_MISSING:'+str(path))
    stage=Path(tempfile.mkdtemp(prefix='etroute-console-enhancements-'))
    snapshots={}
    modes={}
    candidates=[]
    for directory in ('android','device-validator','native','gradle','buildSrc'):
        base=root/directory
        if not base.exists(): continue
        for current, dirs, names in os.walk(base,followlinks=False):
            dirs[:]=[d for d in dirs if d not in ('build','.gradle','.cxx','.git','node_modules')]
            for d in dirs:
                if (Path(current)/d).is_symlink(): raise RuntimeError('SYMLINK_DIRECTORY')
            candidates.extend(Path(current)/n for n in names)
    for name in ('settings.gradle.kts','settings.gradle','build.gradle.kts',
                 'build.gradle','gradle.properties'):
        if (root/name).is_file(): candidates.append(root/name)
    for path in candidates:
        if path.resolve()!=path.absolute(): raise RuntimeError('SYMLINK:'+str(path))
        name=str(path.relative_to(root))
        data=path.read_bytes()
        snapshots[name]=sha(data)
        modes[name]=path.stat().st_mode & 0o777
        target=stage/name
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(data)
    for name,before in originals.items():
        if snapshots.get(name)!=sha(before): raise RuntimeError('SOURCE_CHANGED_BEFORE_BUILD')
    for name,data in updates.items(): (stage/name).write_bytes(data)
    init=stage/'console-build.init.gradle'
    init.write_text('''allprojects { project ->
    project.plugins.withId('com.android.application') {
        if (project.path == ':device-validator') {
            project.extensions.getByName('androidComponents').finalizeDsl { android ->
                android.buildTypes.getByName('debug').applicationIdSuffix = '.console'
            }
        }
    }
}
''')
    env=dict(os.environ,JAVA_HOME=str(java),ANDROID_HOME=str(sdk),ANDROID_SDK_ROOT=str(sdk))
    env['PATH']=str(java/'bin')+os.pathsep+env.get('PATH','')
    log=stage/'build.log'
    print('BUILD_LOG='+str(log),flush=True)
    print('STAGED_ANDROID_BUILD=RUNNING',flush=True)
    with log.open('wb') as output:
        process=subprocess.Popen(['bash',str(gradle),'--init-script',str(init),
            ':device-validator:assembleDebug','--no-daemon','--console=plain',
            '--max-workers=2','--stacktrace'],cwd=stage,env=env,stdout=output,stderr=subprocess.STDOUT)
        while True:
            try: code=process.wait(timeout=10); break
            except subprocess.TimeoutExpired: print('.',end='',flush=True)
    print('\nGRADLE_RC='+str(code))
    if code:
        with log.open(errors='replace') as stream: print(''.join(deque(stream,maxlen=45)))
        raise RuntimeError('BUILD_FAILED; project sources unchanged')
    apk=stage/'device-validator/build/outputs/apk/debug/device-validator-debug.apk'
    result=run([str(aapt),'dump','badging',str(apk)],env=env).decode()
    match=re.search(r"^package: name='([^']+)'",result,re.M)
    if not match or match.group(1)!='org.nemack.universalfilelab.etroute.validator.console':
        raise RuntimeError('CONSOLE_APPLICATION_ID_MISMATCH')
    for name,digest in snapshots.items():
        path=root/name
        if path.resolve()!=path.absolute() or not path.is_file() or sha(path.read_bytes())!=digest:
            raise RuntimeError('SOURCE_CHANGED_DURING_BUILD:'+name)
    backup=stage/'originals'
    for name,before in originals.items():
        path=backup/name; path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(before)
    destination=root/'device-validator/build/outputs/apk/debug/ETroute-Console-debug.apk'
    if destination.resolve()!=destination.absolute(): raise RuntimeError('APK_SYMLINK')
    applied=[]
    try:
        for name,data in updates.items():
            if originals[name]!=data:
                if (root/name).read_bytes()!=originals[name]: raise RuntimeError('SOURCE_DRIFT:'+name)
                atomic(root/name,data,modes[name]); applied.append(name)
        atomic(destination,apk.read_bytes())
    except Exception:
        for name in reversed(applied):
            if (root/name).read_bytes()==updates[name]: atomic(root/name,originals[name],modes[name])
        raise
    print('CONSOLE_ENHANCEMENTS=APPLIED')
    print('SOURCE_FILES_UPDATED='+str(len(applied)))
    print('BACKUP='+str(backup))
    print('APK='+str(destination))
    print('APK_SHA256='+sha(destination.read_bytes()))
    print('DEVICE_VALIDATION=PENDING')

if __name__=='__main__':
    status=0
    try: main()
    except Exception as error:
        status=1
        print('CONSOLE_ENHANCEMENTS=STOPPED:'+str(error))
    finally:
        print('REMOTE_WRITES=NONE')
        print('TERMINAL_ALIVE=PASS')
    sys.exit(status)
