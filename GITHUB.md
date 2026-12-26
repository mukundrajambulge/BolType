# Put Lekhani on GitHub

Lekhani was called BolType until version 33

Your Lekhani project folder is already set up with Git and has its first commit. Pick **one** way below to upload it to GitHub on Windows.

## Way 1: GitHub Desktop (easiest)

1. Install GitHub Desktop from `desktop.github.com` and sign in.
2. Click **File > Add local repository** and choose your Lekhani project folder.
3. Click **Publish repository**.
4. Keep **Keep this code private** ticked, then click **Publish repository** again.

## Way 2: GitHub website

1. On GitHub, create a new **Private** repository named `Lekhani`. Leave it empty (no README).
2. Open PowerShell inside your Lekhani project folder.
3. Run these two commands (replace `URL` with your new repository's HTTPS URL):

```powershell
git remote add origin URL
git push -u origin main
```

## Upload later changes

- **GitHub Desktop:** Write a short message, click **Commit to main**, then click **Push origin**.
- **PowerShell:** Run `git add .`, then `git commit -m "Describe your change"`, then `git push`.

## What is left out on purpose

These are not in the folder, so they are not uploaded:

- `server.json`
- Keys
- Personal data
- Speech models (`install.py` downloads them for you)

## Install on another Windows laptop

1. Install **Python 3.12** or newer.
2. Open your repository on GitHub, click **Code > Download ZIP**, and extract it.
3. Open PowerShell in the extracted folder and run: `python install.py`

After setup, Lekhani works offline without a server.
