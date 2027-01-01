# ASX 300 range scanner (test to try branches)

Finds stocks in the ASX 300 that traded in repeatable flat ranges: holding above a
support level and below a resistance level while bouncing between them. It reports
those levels and judges each range walk-forward, using only what happens after the
range could first have been spotted.

This is a personal research tool. It uses Yahoo Finance prices, which are unofficial
and licensed for personal use only.

## Setup

```sh
python3.13 -m venv .venv
.venv/bin/pip install -r requirements.txt pytest
```

`requirements.txt` pins the exact library versions the app is tested with. `yfinance` is only
used to download prices; the app starts and works on existing prices without it. Installing
packages runs code from them, so install from the standard package index only.

### Windows, from the zip

For someone who just wants to use the app on a Windows 10 or 11 PC:

1. Download the project as a zip (on GitHub: **Code**, then **Download ZIP**), right-click it,
   choose **Extract All...**, and keep the extracted folder somewhere permanent that OneDrive
   does not sync (for example a new folder in the user folder, rather than Documents or the
   Desktop). The app cannot run from inside the zip.
2. Right-click **Setup-Windows.ps1** and choose **Run with PowerShell** (double-clicking a
   `.ps1` file only opens it in Notepad). Or open the folder, click the address bar, type
   `powershell`, press Enter and paste:

   ```
   powershell -NoProfile -ExecutionPolicy Bypass -File .\Setup-Windows.ps1
   ```

   Setup needs the internet, takes a few minutes the first time and needs no administrator
   rights (it also works if started as administrator). It downloads uv (a Python installer)
   from its official GitHub release into `windows/tools`, checking it against the checksum
   written in the script, then uses uv to install Python 3.13 and the libraries in
   `requirements.txt` into a `.venv` folder inside the project folder, and puts an
   **ASX Range Scanner** shortcut with a rising-chart icon on the desktop. Every step is
   written out in `Setup-Windows.ps1`. If Windows blocks PowerShell itself, the PC is probably
   in *S mode*, which only runs apps from the Microsoft Store; the app cannot run until the PC
   is switched out of S mode (a free, one-way change in Settings). If *Smart App Control*
   blocks a file, that PC only runs programs Microsoft already knows; see Known limitations.
3. Double-click the desktop shortcut (it starts PowerShell directly). The app opens in the
   browser at `http://localhost:8501`; the first time, press **Download prices**. A minimised
   *ASX Range Scanner* window in the taskbar keeps the app running: close it to quit. The app
   only listens on that PC, not on the network, and sends no usage statistics.

To move to a newer version, download the new zip, extract it over the old folder (the `.venv`
folder and the downloaded prices stay) and run **Setup-Windows.ps1** again; a copy connected as
below updates itself instead (a newer zip extracted over it returns to the latest release at its
next start online). Windows on ARM
processors is untested. `windows/make_icon.py` redraws the icon.

### A friend's copy that updates itself (and can be switched off)

A Windows copy can also update itself every time it starts from the `stable` branch of a private
GitHub repository, and stop working when you remove its access. `stable` holds only *releases*:
each one is a snapshot of `main`'s files, with no history and no prices, made by
`tools/release.sh`. The friend's copy only ever downloads `stable`.

`stable` lives in this repository (`prateekrai4/wall_street`). A GitHub deploy key cannot be
limited to one branch, though, so the key on the friend's PC could also read `main` and this
repository's whole history, which includes the 27 and 29 Dec 2026 Yahoo price snapshots; that
is accepted. Releasing to a separate empty private repository instead avoids it, with the same
commands and that repository's address.

**Once, on your Mac**

1. Commit your changes on `main` (a release is `main` as committed; the script refuses to
   release uncommitted work, files `.gitignore` leaves out, or a version without the update
   check), then publish the first release:

   ```sh
   tools/release.sh git@github.com:prateekrai4/wall_street.git
   ```
2. Download the friend's zip from that release: on GitHub, switch the branch to `stable`, then
   **Code**, **Download ZIP**.

**Once, at your friend's PC** (after the setup above)

3. Right-click **Connect-Windows.ps1** and choose **Run with PowerShell**, or in PowerShell in
   the app folder run `powershell -NoProfile -ExecutionPolicy Bypass -File .\Connect-Windows.ps1`.
4. Paste the repository (`prateekrai4/wall_street`). The script downloads a portable Git
   when Git is not installed (checked against its published checksum), makes an access key on
   that PC (kept in
   `%LOCALAPPDATA%\ASXRangeScanner\access`, never in the app folder), shows its public half,
   copies it and opens the repository's **Add deploy key** page.
5. Sign in to GitHub there, give the key a title, paste it, leave **Allow write access**
   unticked and click **Add key**. Back in the window, press Enter. When GitHub accepts the key,
   the folder becomes a copy of the repository's `stable` branch; the downloaded prices stay.
   Keep a copy of the public key line it showed, to restore access later.

**From then on**

- **Release an update:** `tools/release.sh git@github.com:prateekrai4/wall_street.git`. Each
  release is one commit of this repository's `main` files (no history, no prices) on top of the
  last; your friend's copy picks it up at its next start, reinstalling libraries when
  `requirements.txt` changed and staying on the previous release if that fails.
- **Switch it off:** `tools/release.sh … --switch-off` releases a `SWITCHED_OFF` file: at its
  next start the app shows only *Git error 128*, and stays that way offline. It keeps checking
  for updates, so `tools/release.sh … --switch-on` (or any normal release) turns it back on.
  The copy must start once online for either to arrive.
- **Cut off access:** delete the deploy key (repository **Settings**, **Deploy keys**). At the
  next start with internet, or the next **Download prices** or **Update prices**, GitHub refuses
  the key: the app shows
  only *Git error 128* and remembers it, so it stays locked offline too. Adding the same public
  key again restores it at the next start online.
- **Without internet** the app opens the version it has, unless it is already locked or
  switched off. A fault on that PC itself (an unreadable key file, for instance) never locks it;
  it opens the current version.

Limits: the lock lives in the app on someone else's PC, so it stops normal use, not a
determined person. A copy that never goes online again is never stopped. Someone technical could
edit the code, delete the `.git` folder or `%LOCALAPPDATA%\ASXRangeScanner`, or run a fresh
unzip, which is never connected and so never locked. Networks that block SSH (port 22) look like
no internet, so updates wait. If GitHub ever changes its SSH host keys (pinned in
`rangescan/selfupdate.py`), the copy can no longer check or update and simply opens as it is:
update the keys, release, and set the copy up again from a fresh zip and one connect. The friend also receives this README and the code, so they can read how the lock
works. Only the deploy key, never your own GitHub login, is on that PC, and it can only read the
friend repository.

Prices are not kept in Git, because Yahoo's data is licensed for personal use only. A fresh
copy of the project opens on the **Download prices** screen: press it to fetch five years of
daily prices from Yahoo and run the scan (about two minutes). After that, **Update prices**
refreshes them; see *Updating prices*.

## Run

```sh
.venv/bin/python -m rangescan calibrate          # choose default settings (takes a while)
.venv/bin/python -m rangescan run                # analyse the universe and write results/
.venv/bin/streamlit run app/streamlit_app.py     # open the app
```

The app has three tabs: **Research screener**, **Live watchlist** and **Strategy backtest**.

The **Industry** list above the tabs narrows all three to one industry (ASX's GICS industry
groups, 24 of them); it starts on *All industries*. Ranks and the slight, moderate and high trend
grades still compare each stock with the whole list, not just its industry. In the backtest,
stocks you switched off and trades you unticked in other industries are remembered.

The screener shows one table of every stock that has a price file, for the horizon you pick
(short or long). Stocks are ranked by reliability score; stocks with fewer than 2 tests (no
score) come after them, and stocks with too little history to analyse (under 250 trading
days) come last with blank statistics. Besides the rank, score, hold rate, holds, tests,
ranges, time in range, open ranges and the latest range, each row has the stock's 52-week
high and low (the last 250 trading days) and three trend labels: **6 months Trend**,
**12 months Trend** and **Current Trend** (see *How ranges are found* for how each is set).

The **Stock** box under the table lists the same stocks, and you can type a code or name to
search it. The first visit starts on the top-ranked stock, and your choice then stays when
you change the horizon. Every stock gets its chart, with a note under the box when it has
no score or was not analysed. The chart draws the stock's support and resistance lines for
its ranges on both horizons, whichever horizon the table is showing (the range table under
the chart has a *horizon* column, and hovering a line names its horizon and range number).

Each stock's chart can be shown in daily, weekly, monthly or yearly periods, as candles, a
closing-price line, or both. The view only regroups the prices: ranges are always
detected on daily prices and drawn at their daily dates, and grouped candles are centred
on their period. Checkboxes add the 20-, 50- and 200-day moving averages (the same daily
averages that define the trend labels), each with a colour key that matches the legend.
*Show 52-week high and low* adds two dashed lines at the highest high and lowest low of the
last 250 trading days (the same figures the watchlist uses). *Show 6-month best-fit line* and
*Show 12-month best-fit line* draw a straight least-squares line through the last 126 or 250
daily closes; the legend names its trend label and its change along the line. A line is only
drawn when the stock has a full window of prices. All three are off by default and available
on every chart, in the screener and the watchlist.

Under the price chart, two panels share its time axis:

- **Volume:** each period's total, green when the period closed up and red when it
  closed down, with an optional 20-period average line. One huge day (a takeover bid, an index
  rebalance) can be 40 times the usual and flatten every other bar, so the axis stops at 1.2
  times the 98th percentile of the bars in view and the biggest bars above it are labelled with
  their volume (at most six, kept apart). A note under the chart says where the axis stops.
  *Show full volume range* scales to the biggest bar instead. Charts with fewer than 30 bars
  are never capped.
- **RSI (14):** Wilder's method on the displayed period's closes, with lines at 70 and 30.

Every panel carries its own dates: a label for each year or month (the label changes with the
zoom, from year to month to day) and a small tick for each month between them.

**Reading the chart.** Hovering shows the date's open, high, low and close, the volume or the
RSI. **Clicking anywhere on the price, volume or RSI panel** puts a dotted vertical line at that
date through all three panels, labelled with the date, so a move in price can be read against
the volume and RSI on the same day. The click snaps to the nearest bar, and in a weekly, monthly
or yearly view it marks the whole period. Under the chart:

- **Chart markers** lists the dates; remove one with its cross, or use *Clear markers*. Markers
  stay when you change stock or view, so the same dates can be compared across stocks. Each
  tab's chart keeps its own markers.
- A table shows the close, volume and RSI at each marker, the change in the close since the
  previous marker and the days between them.
- **Date range** shows only a window of dates and refits the price and volume scales to it.
  Dragging on the chart also zooms, but Streamlit redraws the chart when you place a marker and
  that zoom resets, so use the date range for a zoom that stays.

Clicking works through Plotly's point selection, which only selects points of line or marker
traces. The candles and the volume bars therefore take no hover or click themselves; an
invisible marker on each period carries the open-high-low-close and volume tooltips and the
click.

Both panels are display only.

## Updating prices

With no results, the app opens on a **Download prices** screen instead of the tabs (the
button reads **Analyse prices** when price files are already there but have not been
analysed). Once there are results, the date of the latest price and an **Update prices**
button sit above the tabs. **Download prices** and **Update prices** run all three steps
below; **Analyse prices** runs only step 3:

1. Download five years of daily prices for every stock in `data/universe/asx300_composite.csv`
   from Yahoo Finance, through `yfinance`, in batches of 50, retrying each failed stock once
   on its own. Only the Yahoo symbols are sent. The files keep the cached layout: prices are
   split-adjusted but not dividend-adjusted, and rows with no prices are dropped unless a
   dividend or split falls on them. The whole history is fetched each time, because Yahoo
   rewrites old prices after splits and consolidations.
2. Swap the new prices in only when at least 90% of the stocks arrive. About six delisted
   codes always fail, and once 90% can no longer be reached the remaining retries are
   skipped. Below 90% the current prices are left exactly as they were and the app says how
   many stocks failed; if the download stops part-way for another reason, they are also left
   as they were and the app names the error. The replaced folder is
   kept as one previous copy, `data/prices/yahoo_daily_5y.previous/`, and each update
   replaces the older copy. A short report (`update_report.json`) sits with the prices.
3. Rerun the scan with the settings recorded in the current results (the calibrated
   defaults when there are none), into a staging folder, then move its four files into
   `results/` together: the current files are set aside first and moved back if any step
   fails. If the scan or that move fails, the previous prices are put back too, so prices
   and results match. Folder and file moves are retried for a few seconds, because Windows
   can briefly hold a file that was just written.

An update takes about one and a half to two minutes. It runs in the background: a progress
bar shows each step, the tabs keep working meanwhile, **Update prices** and the screener's
**Re-run analysis** are greyed out until it finishes (another press does nothing), and the
page refreshes with the new data when it is done. For the last half-minute or so, while the
scan runs, a tab that reloads prices can show the new prices against the old results.
Quitting the app lets a running update finish first. The result stays above the tabs of the
browser window that started the update: how many stocks arrived and up to which date, or
why the update failed. Without `yfinance` installed, Download prices and Update prices say so and change
nothing. `yfinance` keeps its own cache, including Yahoo session cookies, in
`data/prices/yfinance_cache/`.

An update during ASX trading hours stores the day's unfinished bar as the latest price; the
next update after the close replaces it.

The app reads its folders from `RANGESCAN_PRICES_DIR` and `RANGESCAN_RESULTS_DIR` when they
are set, so it can also run against other folders, for example empty ones to try a first
download.

**Prices and results stay out of Git.** Yahoo's prices are for personal use only, so
`.gitignore` leaves out the prices (`data/prices/yahoo_daily_5y/`, `download_report.json`),
everything computed from them (`results/*.csv`, `results/run_summary.json`), and the
`yahoo_daily_5y.previous/`, `yahoo_daily_5y.partial/`, `results.partial/`,
`results.previous/` and `yfinance_cache/` folders (the cache holds Yahoo session cookies).
Each copy downloads its own prices. The calibrated settings in `results/calibration/` stay in
Git, because the scan needs them. Commits made before this change still contain the 27 and
29 Dec 2026 price snapshots, so this repository's history must not be shared publicly.
`results.previous/` only stays behind if an update could not move the old results back; the
app then names it, and refuses to update again until its files are moved back into
`results/` or the folder is deleted.

## Live watchlist

The watchlist works from the downloaded prices and shows their date ("Prices as of ...").
It is as current as the last **Update prices**. Its four sections sit in
collapsible panels, all open at first. Each panel holds its own control:

- **52 wk AVG** holds two panels of its own, one above the other, each of which can be
  collapsed:
  - **Near 52-week high** and **Near 52-week low:** stocks whose last close is within the
    closeness setting of the highest high or lowest low of the last 250 trading days.
    Stocks that left the ASX 300 in the past year are included, marked in the *In index
    now* column.
- **Trend Alerts:** stocks whose Current Trend (the 20/50/200-day order) is different now
  from N trading days ago, with N set by a slider. Each row shows the trend then and the
  trend now. Moves to or from sideways count, and a stock that was back where it started
  is not listed, because only the two ends are compared. A stock with under 200 days of
  prices at the earlier date was unlabelled then, so it is left out.
- **Range Alerts:** stocks that moved into an uptrend or a downtrend within the alert
  window, using the same 20/50/200-day trend labels as the screener. Each row shows the
  previous trend and the trend now, so a move that has already reversed is visible. A
  move back to sideways does not raise an alert. Range columns show the stock's range
  that matters most for the alert: a breakout within 5 trading days either side of the
  trend entry (shown as *Breakout near entry*, up or down), otherwise its latest open
  range, otherwise its latest breakout. They are blank when the stock has never had a
  confirmed range. A move into a new trend often follows a breakout, so most alert stocks
  have no open range.
- **Current Detected Ranges:** intact ranges, meaning confirmed ranges (short and long)
  that have not broken out, read from `results/`. Each shows where the last close sits in
  the range and the company's reliability score, hold rate, tests and number of ranges from
  all its past ranges on that horizon. *Include recent breakouts* also lists ranges that
  broke out within its window, with their status and breakout date, so a range confirmed
  recently stays visible after it breaks.

Controls and their defaults:

| Panel | Control | Default |
|---|---|---|
| 52 wk AVG | Within this % of the 52-week high or low | 2% |
| Trend Alerts | Trend alerts: trend changed from N trading days ago | 5 (1 to 60) |
| Range Alerts | Range alerts: trend entered within the last N trading days | 5 (up to 20) |
| Current Detected Ranges | Recently confirmed only | Off; when on, ranges confirmed within the last 60 trading days |
| Current Detected Ranges | Include recent breakouts | Off; when on, also ranges that broke out within the last 60 trading days |

Click a row in any section to show that stock's chart below, with the same controls as
the screener and its range lines for both horizons. The most recent click wins.

## Strategy backtest

The backtest simulates trading strategies on the downloaded prices and `results/ranges.csv`,
and only reads them. Each strategy is a
plug-in, and two come with the app: **Trend (20/50/200)** and **Zone**.

Every trade invests the same dollar amount, with no compounding, and pays the cost on the
buy and again on the sell:

net profit = amount x (exit price / entry price x (1 - cost) - 1 - cost)

Buy-and-hold uses the same formula. Long only. Dividends are not added, because the prices
are not dividend-adjusted.

### Trend (20/50/200)

Trades every ASX 300 stock with at least 250 trading days of history, using the same daily
trend labels as the screener: uptrend when the 20-day average is above the 50-day, which is
above the 200-day. A label is only known after the close, so every order fills at the next
day's open.

- **Buy** after a day labelled uptrend whose previous day was sideways or downtrend. A stock
  already in an uptrend when its labels begin (after 200 days of prices) waits for its next
  change into an uptrend.
- **Sell** after the first day, from the entry day on, that meets the exit setting:
  - *Turns to downtrend* (default): the label is downtrend, so sideways spells are held through.
  - *Turns sideways or down*: the label is anything other than uptrend.
- One position at a time per stock. A new buy needs a new change into an uptrend.
- A signal on the last day of data cannot fill. A position still open at the end is valued at
  the last close and marked *Still open*.
- **Buy-and-hold:** each stock bought at the open after its first labelled day and held to
  the last close.
- **Splits:** entry period (before 2025 or from 2025), and closed or still open.

### Zone

Trades each confirmed range on its own, from the first trading day after its confirmation
day, using the levels known then:

- **Buy** at support + tolerance when the day's low reaches it, or at the open when the open
  is already at or below it.
- **Sell** at resistance - tolerance when the day's high reaches it, or at the open when the
  open is already at or above it.
- **Stop** at support - stop tolerance multiple x tolerance - stop ATR multiple x ATR. The ATR
  is the one from the confirmation day, rebuilt as tolerance / the scanner's `tolerance_atr`
  setting, so it always matches the levels in `ranges.csv`.
  - The stop fills at its level, or at the open after a gap down.
  - When one day reaches both the stop and the sell level, the stop is taken, because daily
    bars cannot show which came first.
  - On the entry day only the stop can trigger.
- After a stop the range takes no more entries. No entry fills on a day that opens at or
  below the stop. After a sell the range can buy again from the next day, one position at a
  time.
- A position still open when the range breaks out exits at the next open (*Range end*). One
  still open at the end of the data is valued at the last close.
- **Buy-and-hold:** bought at the first open after confirmation, sold where the range's
  trades must end.
- **Splits:** horizon, trend at confirmation, and period: calibration (confirmed before 2025)
  or holdout (confirmed from 2025).

### Controls and their defaults

| Where | Control | Default |
|---|---|---|
| Top of the tab, all strategies | Amount per trade ($) | 10,000 |
| Top of the tab, all strategies | Cost per side (%) | 0.2 |
| Trend (20/50/200) | Sell when the trend | Turns to downtrend |
| Zone | Stop tolerance multiple | 1 |
| Zone | Stop ATR multiple | 1 (so the default stop is 1.35 ATR below support) |
| Zone | Trend at confirmation tick boxes | All ticked |
| Every strategy | Stop-loss (%) | Empty (off) |
| Every strategy | Take-profit (%) | Empty (off) |
| Top and worst performers panel | Stocks in each list | 5 (from 1 to 20) |

### Stop-loss and take-profit

Every strategy has two extra fields under its own settings, **Stop-loss (%)** and
**Take-profit (%)**. Both start empty, which means off, so each strategy trades exactly as
described above until a number is typed. They are kept per strategy, like its other settings.

- **Levels:** the stop-loss sits that percentage below the trade's entry price, and the
  take-profit that percentage above it.
- **Fills:** a day that reaches a level sells at the level. A day that opens past it sells at
  the open (*Gap below stop-loss*, *Gap above take-profit*).
- **Same day:** when one day reaches both levels, the stop-loss is taken, because the order of
  the day's moves is unknown. For the same reason, on the entry day only the stop-loss can
  trigger.
- **Trend:** a sell signal from the previous close still sells at the open, before either level.
  After a stop-loss or take-profit exit, the stock waits for its next change into an uptrend,
  as it does after any exit.
- **Zone:** the higher of Zone's own stop and the stop-loss, and the lower of the sell level
  and the take-profit, are the levels that count. A stop-loss or take-profit exit leaves the
  range open for another entry from the next day, unless a stop-loss day also traded through
  Zone's own stop below support, which ends the range. Re-entries add many trades with a
  tight stop-loss: on the current data Zone makes 101 trades with the exits off, 329 at a 1%
  stop-loss, 211 at 2% and 112 at 5%.
- **Chart:** each trade's stop line is the stop that applied to it: the stop-loss for a Trend
  trade, and the higher of Zone's stop and the stop-loss for a Zone trade.

A new strategy gets both fields automatically, and uses them by calling `exit_levels` and
`first_exit` from `rangescan/strategies/base.py` in its daily loop.

### The tab

- **Comparison table:** one row per strategy with its headline figures. Each row uses that
  strategy's ticked trades and switched-on stocks.
- **Strategy picker:** opens one strategy's settings, its figures, its splits, its stocks and
  its chart.
- **Stock panels:** each stock with trades has its own panel, collapsed at first.
  - A switch turns the whole stock off.
  - A tick box per trade leaves that trade out.
  - A Zone trade whose trend at confirmation is unticked stays listed but does not count.
- **Remembering your choices:** ticks and switches stay when you move to another strategy and
  back. Changing a strategy's own settings re-simulates its trades and ticks them all again;
  its stock switches stay.
- **Top and worst performers:** a collapsed panel under the headline figures and split tables,
  with a slider for how many stocks each list shows (default 5). Stocks are ranked by their net
  profit over their
  counted trades, with their trades, win rate and average return per trade, so the lists follow
  the ticks, switches, filters and exits like every other figure. When fewer stocks have counted
  trades than twice the list length, a stock can appear in both lists.
- **Days held: winners and losers:** a histogram of trading days held, winners (net profit above
  zero) in green over losers in red, with a table of trades, winners, losers, win rate and average
  return in each bin of days. It follows the ticks and switches like every other figure. Days held is
  only known once a trade ends, so it describes how the exit rule behaves rather than a signal at
  entry. Trades still open count at their last close, so their days held are cut short.
- **Chart:** pick a stock to see the usual chart with a *Buy* marker at each entry, a *Sell*
  marker at each exit (hover for the reason), and each trade's stop level (the stop that
  applied to it: Zone's stop or the higher stop-loss, or a Trend trade's stop-loss when set).

### Figures

All are worked out from the trades that count:

| Figure | Definition |
|---|---|
| Net profit ($) | Sum of each trade's net profit |
| Trades | Number of trades that count |
| Win rate | Share of those trades with net profit above zero |
| Average return per trade | Net profit / amount, averaged over the trades |
| Total return | Net profit / (amount x trades): the return on all the money put to work. With the same amount in every trade it equals the average return per trade |
| Max drawdown ($) | Largest fall in cumulative net profit, starting from zero, with profits added up by exit date |
| Time in market | Trading days in a position / trading days a position was possible, over the ranges (Zone) or stocks (Trend) those trades belong to |
| Buy-and-hold net profit ($) and average return | The buy-and-hold result for the same ranges (Zone) or stocks (Trend), counting only those with at least one counted trade |

A split row uses only the trades with that value, and the ranges or stocks they belong to.

### Caveats

- Zone's settings were calibrated on data up to the end of 2024, so its calibration-period
  results are in-sample, and its sample is small (about 100 trades).
- Trend's results are dominated by a few very large winners. On the current data the 10
  best trades make close to half the net profit, so look at the win rate and the stock
  panels as well as the total.
- Daily bars cannot order events within a day, and costs are a flat percentage, which
  understates them for small, thinly traded stocks.

### Adding a strategy

1. Write a module in `rangescan/strategies/` that builds a `Strategy` (see `base.py`). It
   needs a key, a name, a description, its settings (numbers or choices), any filters, its
   split columns, and a `simulate(inputs, params)` function. That function returns trades
   and buy-and-hold holdings in the shared columns (`TRADE_COLUMNS`, `HOLDING_COLUMNS`).
   `params` also carries `stop_loss_pct` and `take_profit_pct` (None when off); honour them
   with `exit_levels` and `first_exit` in the daily loop.
2. Register it in `rangescan/strategies/__init__.py`.

The tab then draws its settings, adds it to the picker and the comparison table, and gives it
stock panels, splits and chart markers, with no change to the app.

## How ranges are found

- **Data cleaning.** Zero-volume runs (suspensions) are removed as non-trading days.
  Bars whose close sits outside their high-low range are clamped. One-day moves over
  40% that give back at least half the next day are removed. Every action is listed
  in `results/data_quality.csv`.
- **Current Trend.** Uptrend when the 20-day average is above the 50-day, which is above the
  200-day. Downtrend when the order is reversed. Sideways otherwise. Unlabelled before
  200 days of history. This is also the trend at confirmation used for each range.
- **6 months Trend and 12 months Trend.** A best-fit straight line through the last 126 (6
  months) or 250 (12 months) daily closes. Its gradient sets the label, measured as the
  change along the line as a share of the window's average close, so stocks at different
  prices compare fairly. Under 5% either way is *sideways*. A bigger move is an uptrend or
  downtrend, graded **slight**, **moderate** or **high** by percentile: among all the stocks
  trending the same way, the smallest third of moves are slight, the middle third moderate
  and the largest third high. Up and down are graded separately, and each window separately.
  The grades are relative to the other stocks on the day, so a stock's label can change when
  the others move. A stock with less than a full window of prices is unlabelled.
- **Swing points.** A swing low or high of strength *k* is the extreme of the *k* bars
  either side. It only becomes known *k* bars later.
- **Confirmation (Strict rules).** On each day, using only swing points already known:
  - at least 3 swing lows within tolerance of a flat support level
  - at least 3 swing highs within tolerance of a flat resistance level
  - at least 3 alternating visits to each level, with the touches spanning at least 20
    trading days (the default; the app's *Detection settings* panel can raise it, up to 120)
  - closes mostly inside the band
  - a minimum width

  Tolerance, width and the "move away" distance scale with the 14-day ATR.
- **Horizons.** *Short* when the confirming touches span 20-120 trading days. *Long*
  when they span 250 or more.
- **After confirmation.** Each return to within tolerance of a level is a *test*. It
  *holds* when a later day closes clear of the touch zone by the reset distance (support +
  tolerance + reset, or resistance − tolerance − reset). A day that resolves a hold can't
  also start a new test, so price resting on or hugging a level is one test. A test
  *fails* on a breakout: 2 consecutive closes beyond the level by more than the tolerance.
  This 2-close rule is fixed rather than calibrated, because a single close outside is
  often a one-day poke. A range is never confirmed if such a breakout already happened
  after its last touch. The ex-dividend day and the next trading day are
  excused unless the drop exceeds the dividend plus the tolerance. A range ends at its
  breakout, or is marked open at the end of the data.
- **Reliability score.** The Wilson lower bound of the pooled post-confirmation hold
  rate, for each stock and horizon. It uses z = 1.645: the lower end of a two-sided 90%
  interval, which is the same as a one-sided 95% bound. Ties break on time spent in a confirmed range, then
  on the number of ranges. Fewer than 2 tests means insufficient evidence.

## Outputs (`results/`)

| File | Contents |
|---|---|
| `ranges.csv` | One row per confirmed range: levels, touch and test dates, trend label and split, tests, holds, status |
| `scores.csv` | Ranked scores per stock, horizon and trend filter |
| `data_quality.csv` | Every cleaning action by stock and date |
| `run_summary.json` | Processed and skipped stocks, range counts, data coverage, the Shape Brief return triggers, settings used |
| `calibration/` | Chosen settings, sensitivity table and holdout stability result |

## Known limitations

- **Smart App Control (Windows 11).** It blocks programs and libraries Microsoft does not
  already know and that are not signed. The Python build uv downloads and some library files
  may be among them, and the Windows setup cannot get round it: on such a PC the app only runs
  with Smart App Control turned off (Settings, Privacy & security, Windows Security, App &
  browser control). On many Windows 11 versions it cannot then be turned back on without
  resetting Windows, so that is the PC owner's decision.
- **Survivorship bias.** Stocks delisted before the download have no history, so they
  are skipped.
- **Reversing spikes.** These need the next day's price to identify, so the most recent
  bar is never checked.
- **Long horizon.** With 5 years of data, most stocks have at most one or two testable
  long ranges.
- **Mid-length ranges.** Touches spanning 121-249 trading days are not searched as a
  separate horizon.
- **Formation excursions.** Before confirmation, up to the allowed share of closes (10-15%)
  may sit outside the band, so some long ranges include weeks spent outside it before they
  are confirmed.
- **Penny stocks.** When a stock only trades in tick-sized steps, a tick can be a large
  part of the tolerance.

## Tests

```sh
.venv/bin/python -B -m pytest -p no:cacheprovider -q tests/unit
.venv/bin/python -B -m pytest -p no:cacheprovider -q tests/acceptance   # needs prices and results
```
