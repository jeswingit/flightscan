# Flight Price Fortune Teller

A Tkinter desktop app that fetches flight prices via the [Ignav API](https://ignav.com), stores them in SQLite, and analyzes patterns (day-of-week, lead time, seasonal) to predict when prices are typically cheapest.

## API Sign-Up (Free)

1. Go to [https://ignav.com/signup](https://ignav.com/signup)
2. Create a free account (no credit card required)
3. Copy your API key from the dashboard
4. Add it to a `.env` file in the project root:

```
IGNAV_API_KEY=your_key_here
```

**Free tier:** 1,000 free requests, no rate limit.

## Setup

```bash
cd d:\Cursor\reddit
pip install -r requirements.txt
```

## Run

```bash
python run.py
```

Or:

```bash
python -m flight_fortune.main
```

## Usage

### Exact Dates tab
1. Enter **Origin** and **Destination** (3-letter IATA codes)
2. Set **Departure date** and **Return date** (YYYY-MM-DD)
3. Optionally set filters: preferred airline, max stops, exclude long layovers, exclude separate tickets
4. Click **Search** – round-trip results appear in Results

### Find Best Dates tab
1. Enter **Origin** and **Destination**
2. Set **Trip length (days)** – e.g. 7 for a week-long trip
3. Set **Search window (days ahead)** – e.g. 30 to search the next month
4. Set filters as needed
5. Click **Find Best Dates** – top 10 cheapest date combinations appear

### Price Insights tab
1. Enter route and **Fetch next (days)**
2. Click **Fetch Prices** – stores one-way prices for pattern analysis
3. View **Insights** – cheapest day to fly, best booking window, seasonal patterns

### B2B Features (Travel Agents)
- **Day of week** – Filter by preferred departure/return weekday (e.g. fly Tuesday, return Sunday)
- **Currency** – Choose pricing currency (USD, GBP, EUR, CAD, AUD, etc.)
- **Result details** – Double-click a result for flight numbers, layovers, and booking links
- **Export to CSV** – File > Export Results to CSV for client quotes
- **Markup** – Set markup % for client pricing (Price Insights tab and .env MARKUP_PERCENT)
- **Agency branding** – Set AGENCY_NAME in .env for window title

## Project Structure

```
flight_fortune/
  main.py       - Tkinter GUI
  api_client.py - Ignav API client
  database.py   - SQLite storage
  analyzer.py   - Pattern detection
  config.py     - Load API key from .env
```
