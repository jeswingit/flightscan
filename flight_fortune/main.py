"""Flight Price Fortune Teller - Tkinter GUI."""
import tkinter as tk
from tkinter import ttk, scrolledtext, messagebox, filedialog
from datetime import datetime, timedelta
import threading
import csv
import webbrowser

from flight_fortune.config import get_api_key, get_agency_name, get_markup_percent
from flight_fortune.database import init_db, insert_price, get_latest_prices_per_date
from flight_fortune.api_client import (
    fetch_price_range,
    fetch_round_trip,
    fetch_best_trip_dates,
    fetch_booking_links,
    AIRLINES,
    MARKETS,
)
from flight_fortune.analyzer import get_insights

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _format_itinerary_detail(itinerary: dict) -> str:
    """Format itinerary segments and layovers for display."""
    lines = []
    for leg_name, leg_key in [("Outbound", "outbound"), ("Return", "inbound")]:
        leg = itinerary.get(leg_key)
        if not leg:
            continue
        lines.append(f"\n--- {leg_name} ---")
        segments = leg.get("segments") or []
        for i, seg in enumerate(segments):
            carrier = seg.get("marketing_carrier_code", "")
            fn = seg.get("flight_number", "")
            dep_apt = seg.get("departure_airport", "")
            arr_apt = seg.get("arrival_airport", "")
            dep_time = (seg.get("departure_time_local") or "")[:16].replace("T", " ")
            arr_time = (seg.get("arrival_time_local") or "")[:16].replace("T", " ")
            dur = seg.get("duration_minutes", 0)
            aircraft = seg.get("aircraft", "")
            lines.append(f"  Flight {carrier}{fn}: {dep_apt} {dep_time} -> {arr_apt} {arr_time} ({dur} min) {aircraft}")
            if i < len(segments) - 1:
                arr = seg.get("arrival_time_utc") or seg.get("arrival_time_local")
                dep_next = segments[i + 1].get("departure_time_utc") or segments[i + 1].get("departure_time_local")
                if arr and dep_next:
                    try:
                        arr_dt = datetime.fromisoformat(arr.replace("Z", "+00:00"))
                        dep_dt = datetime.fromisoformat(dep_next.replace("Z", "+00:00"))
                        layover_m = (dep_dt - arr_dt).total_seconds() / 60
                        lines.append(f"    Layover: {int(layover_m)} min")
                    except (ValueError, TypeError):
                        pass
    return "\n".join(lines) if lines else "No details"


class FlightFortuneApp:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title(f"{get_agency_name()} - Flight Price Fortune Teller")
        self.root.geometry("1000x750")
        self.root.minsize(800, 600)

        init_db()
        self._results_data: list[dict] = []
        self._setup_ui()

    def _setup_ui(self):
        self.airline_var = tk.StringVar(value="Any")
        self.stops_var = tk.StringVar(value="Any")
        self.exclude_long_layover_var = tk.BooleanVar(value=False)
        self.exclude_separate_var = tk.BooleanVar(value=False)
        self.market_var = tk.StringVar(value="US - USD")
        self.depart_weekday_var = tk.StringVar(value="Any")
        self.return_weekday_var = tk.StringVar(value="Any")
        self.markup_var = tk.StringVar(value="0")

        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)

        exact_frame = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(exact_frame, text="Exact Dates")
        self._setup_exact_tab(exact_frame)

        best_frame = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(best_frame, text="Find Best Dates")
        self._setup_best_tab(best_frame)

        legacy_frame = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(legacy_frame, text="Price Insights")
        self._setup_legacy_tab(legacy_frame)

        results_frame = ttk.LabelFrame(self.root, text="Results", padding=10)
        results_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)

        tree_frame = ttk.Frame(results_frame)
        tree_frame.pack(fill=tk.BOTH, expand=True)
        self.results_tree = ttk.Treeview(tree_frame, columns=("dep", "ret", "price", "carrier"), show="headings", height=10, selectmode="browse")
        self.results_tree.heading("dep", text="Departure")
        self.results_tree.heading("ret", text="Return")
        self.results_tree.heading("price", text="Price")
        self.results_tree.heading("carrier", text="Carrier")
        self.results_tree.column("dep", width=100)
        self.results_tree.column("ret", width=100)
        self.results_tree.column("price", width=80)
        self.results_tree.column("carrier", width=150)
        scroll = ttk.Scrollbar(tree_frame)
        self.results_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.results_tree.config(yscrollcommand=scroll.set)
        scroll.config(command=self.results_tree.yview)
        self.results_tree.bind("<Double-1>", self._on_result_double_click)

        self.results_text = scrolledtext.ScrolledText(results_frame, wrap=tk.WORD, height=6)
        self.results_text.pack(fill=tk.BOTH, expand=True)
        self.results_text.insert(tk.END, "Search results and insights appear here. Double-click a result for details.\n")

        self.progress = ttk.Progressbar(self.root, mode="indeterminate")
        self.progress.pack(fill=tk.X, padx=10, pady=2)

        menubar = tk.Menu(self.root)
        self.root.config(menu=menubar)
        settings_menu = tk.Menu(menubar, tearoff=0)
        menubar.add_cascade(label="Settings", menu=settings_menu)
        settings_menu.add_command(label="API Key...", command=self._show_api_dialog)
        settings_menu.add_command(label="Agency & Markup...", command=self._show_agency_dialog)
        file_menu = tk.Menu(menubar, tearoff=0)
        menubar.add_cascade(label="File", menu=file_menu)
        file_menu.add_command(label="Export Results to CSV...", command=self._export_csv)

    def _filters_frame(self, parent) -> ttk.Frame:
        f = ttk.LabelFrame(parent, text="Filters", padding=5)
        row = 0

        ttk.Label(f, text="Currency:").grid(row=row, column=0, sticky=tk.W, padx=(0, 5))
        market_combo = ttk.Combobox(f, textvariable=self.market_var, values=[m[0] + " - " + m[1].split(" - ")[0] for m in MARKETS], width=22, state="readonly")
        market_combo.grid(row=row, column=1, padx=5)
        market_combo.current(0)
        row += 1

        ttk.Label(f, text="Preferred airline:").grid(row=row, column=0, sticky=tk.W, padx=(0, 5))
        airline_combo = ttk.Combobox(f, textvariable=self.airline_var, values=[a[1] for a in AIRLINES], width=22, state="readonly")
        airline_combo.grid(row=row, column=1, padx=5)
        airline_combo.current(0)
        row += 1

        ttk.Label(f, text="Max stops:").grid(row=row, column=0, sticky=tk.W, padx=(0, 5))
        stops_combo = ttk.Combobox(f, textvariable=self.stops_var, values=["Any", "0 (nonstop)", "1", "2"], width=12, state="readonly")
        stops_combo.grid(row=row, column=1, padx=5)
        stops_combo.current(0)
        row += 1

        ttk.Label(f, text="Depart on:").grid(row=row, column=0, sticky=tk.W, padx=(0, 5))
        depart_combo = ttk.Combobox(f, textvariable=self.depart_weekday_var, values=["Any"] + WEEKDAYS, width=12, state="readonly")
        depart_combo.grid(row=row, column=1, padx=5)
        depart_combo.current(0)
        row += 1

        ttk.Label(f, text="Return on:").grid(row=row, column=0, sticky=tk.W, padx=(0, 5))
        return_combo = ttk.Combobox(f, textvariable=self.return_weekday_var, values=["Any"] + WEEKDAYS, width=12, state="readonly")
        return_combo.grid(row=row, column=1, padx=5)
        return_combo.current(0)
        row += 1

        ttk.Checkbutton(f, text="Exclude long layovers (>4h)", variable=self.exclude_long_layover_var).grid(row=row, column=0, columnspan=2, sticky=tk.W, padx=5)
        row += 1
        ttk.Checkbutton(f, text="Exclude separate tickets (self-transfer)", variable=self.exclude_separate_var).grid(row=row, column=0, columnspan=2, sticky=tk.W, padx=5)

        return f

    def _get_filters(self) -> dict:
        filters = {}
        market_display = self.market_var.get()
        for code, disp in MARKETS:
            if market_display.startswith(code + " ") or market_display == code:
                filters["market"] = code
                break
        filters["market"] = filters.get("market", "US")
        stops_map = {"Any": None, "0 (nonstop)": 0, "1": 1, "2": 2}
        filters["max_stops"] = stops_map.get(self.stops_var.get(), None)
        airline_display = self.airline_var.get()
        for code, name in AIRLINES:
            if name == airline_display and code != "Any":
                filters["airlines_include"] = [code]
                break
        if self.exclude_separate_var.get():
            filters["allow_separate_tickets"] = False
        return filters

    def _get_weekday_filter(self, var: tk.StringVar) -> int | None:
        val = var.get()
        if val == "Any":
            return None
        try:
            return WEEKDAYS.index(val)
        except ValueError:
            return None

    def _get_markup_price(self, price: float) -> float:
        try:
            pct = float(self.markup_var.get() or "0")
            return price * (1 + pct / 100)
        except ValueError:
            return price

    def _get_exclude_long_layover_hours(self) -> float:
        return 4.0 if self.exclude_long_layover_var.get() else 0.0

    def _setup_exact_tab(self, parent):
        route_f = ttk.LabelFrame(parent, text="Route & Dates", padding=10)
        route_f.pack(fill=tk.X)

        ttk.Label(route_f, text="Origin (IATA):").grid(row=0, column=0, sticky=tk.W, padx=(0, 5))
        self.origin_exact_var = tk.StringVar(value="JFK")
        ttk.Entry(route_f, textvariable=self.origin_exact_var, width=8).grid(row=0, column=1, padx=5)

        ttk.Label(route_f, text="Destination (IATA):").grid(row=0, column=2, sticky=tk.W, padx=(20, 5))
        self.dest_exact_var = tk.StringVar(value="LHR")
        ttk.Entry(route_f, textvariable=self.dest_exact_var, width=8).grid(row=0, column=3, padx=5)

        ttk.Label(route_f, text="Departure date (YYYY-MM-DD):").grid(row=1, column=0, sticky=tk.W, padx=(0, 5), pady=(10, 0))
        self.dep_date_var = tk.StringVar(value=(datetime.now() + timedelta(days=14)).strftime("%Y-%m-%d"))
        ttk.Entry(route_f, textvariable=self.dep_date_var, width=12).grid(row=1, column=1, padx=5, pady=(10, 0))

        ttk.Label(route_f, text="Return date (YYYY-MM-DD):").grid(row=1, column=2, sticky=tk.W, padx=(20, 5), pady=(10, 0))
        self.return_date_var = tk.StringVar(value=(datetime.now() + timedelta(days=21)).strftime("%Y-%m-%d"))
        ttk.Entry(route_f, textvariable=self.return_date_var, width=12).grid(row=1, column=3, padx=5, pady=(10, 0))

        self.search_exact_btn = ttk.Button(route_f, text="Search", command=self._search_exact)
        self.search_exact_btn.grid(row=2, column=0, columnspan=4, pady=15)

        self._filters_frame(parent).pack(fill=tk.X, pady=10)

    def _setup_best_tab(self, parent):
        route_f = ttk.LabelFrame(parent, text="Route & Trip", padding=10)
        route_f.pack(fill=tk.X)

        ttk.Label(route_f, text="Origin (IATA):").grid(row=0, column=0, sticky=tk.W, padx=(0, 5))
        self.origin_best_var = tk.StringVar(value="JFK")
        ttk.Entry(route_f, textvariable=self.origin_best_var, width=8).grid(row=0, column=1, padx=5)

        ttk.Label(route_f, text="Destination (IATA):").grid(row=0, column=2, sticky=tk.W, padx=(20, 5))
        self.dest_best_var = tk.StringVar(value="LHR")
        ttk.Entry(route_f, textvariable=self.dest_best_var, width=8).grid(row=0, column=3, padx=5)

        ttk.Label(route_f, text="Trip length (days):").grid(row=1, column=0, sticky=tk.W, padx=(0, 5), pady=(10, 0))
        self.trip_days_var = tk.StringVar(value="7")
        ttk.Spinbox(route_f, from_=1, to=30, textvariable=self.trip_days_var, width=5).grid(row=1, column=1, padx=5, pady=(10, 0))

        ttk.Label(route_f, text="Search window (days ahead):").grid(row=1, column=2, sticky=tk.W, padx=(20, 5), pady=(10, 0))
        self.search_window_var = tk.StringVar(value="30")
        ttk.Spinbox(route_f, from_=7, to=90, textvariable=self.search_window_var, width=5).grid(row=1, column=3, padx=5, pady=(10, 0))

        self.search_best_btn = ttk.Button(route_f, text="Find Best Dates", command=self._search_best)
        self.search_best_btn.grid(row=2, column=0, columnspan=4, pady=15)

        self._filters_frame(parent).pack(fill=tk.X, pady=10)

    def _setup_legacy_tab(self, parent):
        route_f = ttk.LabelFrame(parent, text="Route & Date Range", padding=10)
        route_f.pack(fill=tk.X)

        ttk.Label(route_f, text="Origin (IATA):").grid(row=0, column=0, sticky=tk.W, padx=(0, 5))
        self.origin_var = tk.StringVar(value="JFK")
        ttk.Entry(route_f, textvariable=self.origin_var, width=8).grid(row=0, column=1, padx=5)

        ttk.Label(route_f, text="Destination (IATA):").grid(row=0, column=2, sticky=tk.W, padx=(20, 5))
        self.dest_var = tk.StringVar(value="LHR")
        ttk.Entry(route_f, textvariable=self.dest_var, width=8).grid(row=0, column=3, padx=5)

        ttk.Label(route_f, text="Fetch next (days):").grid(row=0, column=4, sticky=tk.W, padx=(20, 5))
        self.days_var = tk.StringVar(value="14")
        ttk.Spinbox(route_f, from_=5, to=60, textvariable=self.days_var, width=5).grid(row=0, column=5, padx=5)

        self.fetch_btn = ttk.Button(route_f, text="Fetch Prices", command=self._start_fetch)
        self.fetch_btn.grid(row=0, column=6, padx=20)

        opts_f = ttk.Frame(parent)
        opts_f.pack(fill=tk.X, pady=10)
        ttk.Label(opts_f, text="Currency:").grid(row=0, column=0, sticky=tk.W, padx=(0, 5))
        ttk.Combobox(opts_f, textvariable=self.market_var, values=[m[0] + " - " + m[1].split(" - ")[0] for m in MARKETS], width=18, state="readonly").grid(row=0, column=1, padx=5)
        ttk.Label(opts_f, text="Markup % (for client quote):").grid(row=0, column=2, sticky=tk.W, padx=(20, 5))
        ttk.Entry(opts_f, textvariable=self.markup_var, width=6).grid(row=0, column=3, sticky=tk.W, padx=5)

        self.insights_var = tk.StringVar(value="Fetch prices to see insights.")
        ttk.Label(parent, textvariable=self.insights_var, wraplength=800).pack(anchor=tk.W, pady=5)

    def _show_api_dialog(self):
        key = get_api_key()
        msg = f"Current API key: {key[:20]}..." if key else "No API key set. Add IGNAV_API_KEY in .env"
        messagebox.showinfo("API Key", msg + "\n\nTo change: edit the .env file in the project root.")

    def _show_agency_dialog(self):
        msg = f"Agency: {get_agency_name()}\nMarkup: {get_markup_percent()}%\n\nSet AGENCY_NAME and MARKUP_PERCENT in .env for B2B branding."
        messagebox.showinfo("Agency & Markup", msg)

    def _export_csv(self):
        if not self._results_data:
            messagebox.showinfo("Export", "No results to export. Run a search first.")
            return
        path = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv")])
        if not path:
            return
        try:
            with open(path, "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(["Departure", "Return", "Price", "Currency", "Carrier", "Agency"])
                for r in self._results_data:
                    price = self._get_markup_price(r.get("price", 0))
                    w.writerow([r.get("departure_date", ""), r.get("return_date", ""), f"{price:.2f}", r.get("currency", ""), r.get("carrier", ""), get_agency_name()])
            messagebox.showinfo("Export", f"Exported to {path}")
        except Exception as e:
            messagebox.showerror("Export Error", str(e))

    def _on_result_double_click(self, event):
        sel = self.results_tree.selection()
        if not sel:
            return
        idx = self.results_tree.index(sel[0])
        if idx >= len(self._results_data):
            return
        r = self._results_data[idx]
        itinerary = r.get("itinerary")
        ignav_id = r.get("ignav_id")
        if not itinerary and not ignav_id:
            return
        self._show_trip_detail_dialog(r)

    def _show_trip_detail_dialog(self, result: dict):
        dlg = tk.Toplevel(self.root)
        dlg.title("Trip Details")
        dlg.geometry("550x450")
        dlg.transient(self.root)

        txt = scrolledtext.ScrolledText(dlg, wrap=tk.WORD, height=18)
        txt.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        itinerary = result.get("itinerary", {})
        detail = _format_itinerary_detail(itinerary)
        price = result.get("price", 0)
        currency = result.get("currency", "USD")
        display_price = self._get_markup_price(price)
        txt.insert(tk.END, f"Price: {display_price:.2f} {currency}\n")
        if display_price != price:
            txt.insert(tk.END, f"(Base: {price:.2f} {currency})\n")
        txt.insert(tk.END, detail)

        btn_frame = ttk.Frame(dlg)
        btn_frame.pack(fill=tk.X, padx=10, pady=5)

        def fetch_links():
            api_key = get_api_key()
            ignav_id = result.get("ignav_id")
            if not api_key or not ignav_id:
                txt.insert(tk.END, "\n\nBooking links: Not available (no ignav_id)")
                return
            try:
                filters = self._get_filters()
                market = filters.get("market")
                links = fetch_booking_links(api_key, ignav_id, market)
                txt.insert(tk.END, "\n\n--- Booking Links ---\n")
                for bl in links[:5]:
                    txt.insert(tk.END, f"{bl['provider_name']}: {bl['url'][:60]}...\n")
                txt.insert(tk.END, "\nClick 'Open Booking' to open the first link.\n")
                if links:
                    dlg._first_booking_url = links[0].get("url", "")
            except Exception as e:
                txt.insert(tk.END, f"\n\nError: {e}")

        ttk.Button(btn_frame, text="Fetch Booking Links", command=fetch_links).pack(side=tk.LEFT, padx=5)

        def open_booking():
            url = getattr(dlg, "_first_booking_url", None)
            if url:
                webbrowser.open(url)
            else:
                messagebox.showinfo("Booking", "Click 'Fetch Booking Links' first.")

        ttk.Button(btn_frame, text="Open Booking", command=open_booking).pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_frame, text="Close", command=dlg.destroy).pack(side=tk.LEFT, padx=5)

    def _validate_route(self, origin: str, dest: str) -> bool:
        if not origin or not dest:
            messagebox.showwarning("Missing Input", "Please enter origin and destination (3-letter IATA codes).")
            return False
        if len(origin) != 3 or len(dest) != 3:
            messagebox.showwarning("Invalid Input", "Origin and destination must be 3-letter IATA codes (e.g. JFK, LHR).")
            return False
        return True

    def _populate_tree(self, results: list[dict]):
        for item in self.results_tree.get_children():
            self.results_tree.delete(item)
        self._results_data = results
        for r in results:
            price = self._get_markup_price(r.get("price", 0))
            self.results_tree.insert("", tk.END, values=(
                r.get("departure_date", ""),
                r.get("return_date", ""),
                f"{price:.0f} {r.get('currency', 'USD')}",
                r.get("carrier", ""),
            ))

    def _search_exact(self):
        origin = self.origin_exact_var.get().strip().upper()
        dest = self.dest_exact_var.get().strip().upper()
        if not self._validate_route(origin, dest):
            return

        dep = self.dep_date_var.get().strip()
        ret = self.return_date_var.get().strip()
        try:
            dep_dt = datetime.strptime(dep, "%Y-%m-%d").date()
            ret_dt = datetime.strptime(ret, "%Y-%m-%d").date()
            if ret_dt < dep_dt:
                messagebox.showwarning("Invalid Dates", "Return date must be on or after departure date.")
                return
            dep_wd = self._get_weekday_filter(self.depart_weekday_var)
            ret_wd = self._get_weekday_filter(self.return_weekday_var)
            if dep_wd is not None and dep_dt.weekday() != dep_wd:
                messagebox.showwarning("Day Mismatch", f"Departure date is {WEEKDAYS[dep_dt.weekday()]}, but you selected {WEEKDAYS[dep_wd]}.")
                return
            if ret_wd is not None and ret_dt.weekday() != ret_wd:
                messagebox.showwarning("Day Mismatch", f"Return date is {WEEKDAYS[ret_dt.weekday()]}, but you selected {WEEKDAYS[ret_wd]}.")
                return
        except ValueError:
            messagebox.showwarning("Invalid Dates", "Use YYYY-MM-DD format (e.g. 2025-04-15).")
            return

        api_key = get_api_key()
        if not api_key:
            messagebox.showerror("API Key Missing", "Set IGNAV_API_KEY in .env")
            return

        self.search_exact_btn.config(state=tk.DISABLED)
        self.progress.start(8)
        self.results_text.delete(1.0, tk.END)
        self.results_text.insert(tk.END, f"Searching {origin} -> {dest} ({dep} to {ret})...\n\n")

        def run():
            try:
                filters = self._get_filters()
                layover = self._get_exclude_long_layover_hours()
                trips = fetch_round_trip(api_key, origin, dest, dep, ret, filters=filters, exclude_long_layover_hours=layover)

                def finish():
                    self._populate_tree(trips)
                    self.results_text.insert(tk.END, f"Found {len(trips)} option(s). Double-click for details.\n")
                    self.search_exact_btn.config(state=tk.NORMAL)
                    self.progress.stop()

                self.root.after(0, finish)
            except Exception as e:
                def err():
                    messagebox.showerror("Error", str(e))
                    self.search_exact_btn.config(state=tk.NORMAL)
                    self.progress.stop()
                self.root.after(0, err)

        threading.Thread(target=run, daemon=True).start()

    def _search_best(self):
        origin = self.origin_best_var.get().strip().upper()
        dest = self.dest_best_var.get().strip().upper()
        if not self._validate_route(origin, dest):
            return

        try:
            trip_days = int(self.trip_days_var.get())
            if trip_days < 1 or trip_days > 30:
                trip_days = 7
        except ValueError:
            trip_days = 7

        try:
            window = int(self.search_window_var.get())
            if window < 7 or window > 90:
                window = 30
        except ValueError:
            window = 30

        start = datetime.now().date()
        end = start + timedelta(days=window)
        start_str = start.strftime("%Y-%m-%d")
        end_str = end.strftime("%Y-%m-%d")

        api_key = get_api_key()
        if not api_key:
            messagebox.showerror("API Key Missing", "Set IGNAV_API_KEY in .env")
            return

        self.search_best_btn.config(state=tk.DISABLED)
        self.progress.start(8)
        self.results_text.delete(1.0, tk.END)
        self.results_text.insert(tk.END, f"Finding best {trip_days}-day trips {origin} -> {dest}...\n\n")

        def run():
            try:
                filters = self._get_filters()
                layover = self._get_exclude_long_layover_hours()
                dep_wd = self._get_weekday_filter(self.depart_weekday_var)
                ret_wd = self._get_weekday_filter(self.return_weekday_var)

                def progress_cb(current, total, date_str, err):
                    def update():
                        self.results_text.insert(tk.END, f"  {date_str}: {'Error' if err else 'OK'}\n")
                        self.results_text.see(tk.END)
                        self.root.update_idletasks()
                    self.root.after(0, update)

                results = fetch_best_trip_dates(
                    api_key, origin, dest, trip_days, start_str, end_str,
                    filters=filters, exclude_long_layover_hours=layover,
                    depart_weekday=dep_wd, return_weekday=ret_wd,
                    progress_callback=progress_cb,
                )

                def finish():
                    self._populate_tree(results)
                    self.results_text.insert(tk.END, "\n--- Best dates (by price) ---\n")
                    self.results_text.insert(tk.END, "Double-click a result for details and booking links.\n")
                    if not results:
                        self.results_text.insert(tk.END, "No results found. Try different filters or dates.\n")
                    self.search_best_btn.config(state=tk.NORMAL)
                    self.progress.stop()

                self.root.after(0, finish)
            except Exception as e:
                def err():
                    messagebox.showerror("Error", str(e))
                    self.search_best_btn.config(state=tk.NORMAL)
                    self.progress.stop()
                self.root.after(0, err)

        threading.Thread(target=run, daemon=True).start()

    def _start_fetch(self):
        origin = self.origin_var.get().strip().upper()
        dest = self.dest_var.get().strip().upper()
        if not self._validate_route(origin, dest):
            return

        api_key = get_api_key()
        if not api_key:
            messagebox.showerror("API Key Missing", "Set IGNAV_API_KEY in .env")
            return

        try:
            days = int(self.days_var.get())
            if days < 5 or days > 60:
                days = 14
        except ValueError:
            days = 14

        start = datetime.now().date()
        end = start + timedelta(days=days)
        start_str = start.strftime("%Y-%m-%d")
        end_str = end.strftime("%Y-%m-%d")

        self.fetch_btn.config(state=tk.DISABLED)
        self.progress.start(8)

        def run():
            try:
                def progress_cb(current, total, date_str, err):
                    def update():
                        self.results_text.insert(tk.END, f"  {date_str}: {'Error' if err else 'OK'}\n")
                        self.results_text.see(tk.END)
                        self.root.update_idletasks()
                    self.root.after(0, update)

                self.root.after(0, lambda: self.results_text.delete(1.0, tk.END))
                self.root.after(0, lambda: self.results_text.insert(tk.END, f"Fetching {origin} -> {dest} ({start_str} to {end_str})...\n\n"))

                filters = self._get_filters()
                market = filters.get("market")
                results = fetch_price_range(api_key, origin, dest, start_str, end_str, market=market, progress_callback=progress_cb)

                for r in results:
                    if r.get("price") is not None:
                        insert_price(origin, dest, r["date"], r["price"], r.get("currency", "USD"))

                prices = get_latest_prices_per_date(origin, dest)
                insights = get_insights(prices)

                def finish():
                    self.results_text.insert(tk.END, "\n--- Done ---\n")
                    for r in results:
                        price_str = f"{r['price']:.0f} {r.get('currency', 'USD')}" if r.get("price") else "N/A"
                        self.results_text.insert(tk.END, f"  {r['date']}: {price_str}\n")
                    self.insights_var.set(insights["summary"])
                    self.fetch_btn.config(state=tk.NORMAL)
                    self.progress.stop()

                self.root.after(0, finish)
            except Exception as e:
                def finish_err():
                    messagebox.showerror("Error", str(e))
                    self.fetch_btn.config(state=tk.NORMAL)
                    self.progress.stop()
                self.root.after(0, finish_err)

        threading.Thread(target=run, daemon=True).start()

    def run(self):
        self.root.mainloop()


def main():
    app = FlightFortuneApp()
    app.run()


if __name__ == "__main__":
    main()
