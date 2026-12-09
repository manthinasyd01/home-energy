# Home energy report

Pulls data from your Fox ESS inverter and Amber Electric and turns it into a report.

- `energy_report.py` makes a one-day chart on your own PC.
- `build_site.py` + `template.html` make a web page covering the last 7 days.
- `.github/workflows/energy-report.yml` makes GitHub rebuild that page every 8 hours.

## Run it on your PC

```
python -m pip install -r requirements.txt
python energy_report.py              # yesterday, as a PNG chart
python build_site.py                 # last 7 days, as site/index.html
```

Your keys go in a file called `.env` (copy `env.example`). Never upload `.env` anywhere.

## Put it on the web, refreshed every 8 hours

1. Create a new **public** repository on GitHub, for example `home-energy`.
2. Upload these files to it, keeping the `.github/workflows` folder structure:
   `energy_report.py`, `build_site.py`, `template.html`, `requirements.txt`, `.gitignore`, `README.md`, `.github/workflows/energy-report.yml`.
   Do **not** upload `.env`.
3. In the repository, go to **Settings → Secrets and variables → Actions → New repository secret**, and add three secrets:
   `FOX_API_KEY`, `FOX_INVERTER_SN` and `AMBER_API_KEY`.
4. Go to **Settings → Pages**, and under "Build and deployment" set **Source** to **GitHub Actions**.
5. Go to the **Actions** tab, click **Energy report**, then **Run workflow**. After about a minute, your page is live at
   `https://<your-username>.github.io/<repository-name>/`.

After that it updates by itself at about 1 am, 9 am and 5 pm (Sydney summer time).

## Good to know

- The page is public: anyone with the link can see your energy numbers. Your keys stay secret in GitHub.
- GitHub pauses timed runs on repositories with no activity for 60 days. If the page stops updating, open the Actions tab and re-enable it.
- Amber's usage data lags about a day, so "Today so far" shows solar and battery but no bill yet.
