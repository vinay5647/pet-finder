import subprocess, sys, os
repo_url = sys.argv[1] if len(sys.argv) > 1 else ''
if not repo_url:
    print('Usage: python push_to_github.py <repo_url>')
    sys.exit(2)

def run(cmd):
    print('> ', cmd)
    p = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    print('returncode=', p.returncode)
    if p.stdout:
        print('stdout:\n', p.stdout)
    if p.stderr:
        print('stderr:\n', p.stderr)
    return p.returncode

# ensure in repo root
root = os.path.dirname(__file__)
os.chdir(root)

# init git if needed
if not os.path.isdir(os.path.join(root, '.git')):
    run('git init')

# add .gitignore and everything
run('git add .gitignore')
run('git add -A')
# commit if there are changes
rc = run('git rev-parse --verify HEAD >/dev/null 2>&1 || echo nohead')
# commit
run('git commit -m "Initial commit: pet finder app" || echo "No new commit"')
# set branch
run('git branch -M main')
# set remote
run(f'git remote remove origin || true')
run(f'git remote add origin {repo_url}')
# push
rc = run('git push -u origin main')
if rc != 0:
    print('Push failed (likely auth). Please ensure you have git credentials set (SSH key or HTTPS credentials).')
else:
    print('Push succeeded')
