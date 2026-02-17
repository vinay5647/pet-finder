# Pet Lost & Found — Run locally

Steps to run the app locally on Windows:

1. (Optional but recommended) Create and activate a virtual environment:

```powershell
python -m venv venv
venv\Scripts\Activate.ps1
```

2. Install dependencies. IMPORTANT: installing `torch` is platform-specific — use the selector at https://pytorch.org/get-started/locally/ to get the correct command for your CPU/CUDA and Python version. After choosing the right command, run it, then:

```powershell
pip install -r requirements.txt
```

3. Run the app:

```powershell
python app.py
```

4. Open a browser and visit: http://127.0.0.1:5000/

If you want, I can try to install the dependencies and start the server now. Note that downloading and installing `torch` may take a long time and might require selecting a specific wheel for Windows.
