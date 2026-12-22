"""Stacked event study: do major free updates bring a Steam game more new reviews? Follows ANALYSIS_PLAN.md."""
import math
import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

# All of these come from ANALYSIS_PLAN.md and were set before running the test
PRE, POST = 6, 5                 # each update is looked at from 6 months before to 5 months after
REF = -2                         # baseline month. The month right before is left out (hype, late posts)
EVENT_TIMES = np.arange(-PRE, POST + 1)
LATE_IN_MONTH = 16               # posts from the 16th on count from the next month
CLEAN_MONTHS = 6                 # control games: no major update within 6 months either side
PRE_TREND_TIMES = [-6, -5, -4, -3]
ALPHA = 0.05
N_SEGMENTS = 8
SEGMENT_ALPHA = ALPHA / N_SEGMENTS
N_PLACEBO = 200
SEED = 2026
BIG_FIX_WORDS = 1_500            # big bug fix / balance update: 1,500+ words
BIG_FIX_MULTIPLE = 4             # and 4x the game's usual update post
SMD_FLAG = 0.1                   # balance check: standardized difference that gets flagged
SALES_PER_REVIEW = [20, 30, 50]
# Added after the plan (see the notebook): games were picked by today's review count, which
# includes the reviews after the update. The corrected sample only uses games, update and control
# alike, that already had this many reviews by the baseline month, and measures size at that month
MIN_REVIEWS_BEFORE = 2_000
STUDIO_SHARE = 0.70              # Steam keeps 30%

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "processed"
RESULTS = ROOT / "reports" / "event_study_results.csv"

POS = {k: i for i, k in enumerate(EVENT_TIMES)}       # event month -> column in a window
REGRESSORS = [k for k in EVENT_TIMES if k != REF]     # one coefficient per month except the baseline
AFTER = [k for k in EVENT_TIMES if k >= 0]
NORMAL = NormalDist()


class Panel:
    """Every game's monthly reviews as game x month arrays, plus where its major updates are.
    corrected=True is the sample used for the main results: a game only counts (as an update game
    or a control) for an update month if it already had MIN_REVIEWS_BEFORE reviews by the baseline
    month, and game size is its review count at that month. corrected=False is the plan as written:
    any game in the study, sized by its review count today."""

    def __init__(self, reviews, games, updates, corrected=True):
        self.corrected = corrected
        reviews = reviews.copy()
        reviews["m"] = pd.PeriodIndex(reviews["month"], freq="M").asi8
        self.appids = np.sort(reviews["appid"].unique())
        self.row = pd.Series(np.arange(len(self.appids)), index=self.appids)
        self.m_min = int(reviews["m"].min())
        n_months = int(reviews["m"].max()) - self.m_min + 1
        r = self.row[reviews["appid"]].to_numpy()
        c = (reviews["m"] - self.m_min).to_numpy()

        def wide(values, fill):
            out = np.full((len(self.appids), n_months), fill, dtype=float)
            out[r, c] = values
            return out

        self.n = wide(reviews["reviews"], np.nan)
        self.up = wide(reviews["reviews_up"], np.nan)
        self.y = np.log1p(self.n)
        self.cum = np.nancumsum(self.n, axis=1)        # reviews so far, through each month
        self.spike = wide(reviews["negative_spike"].astype(float), 0).astype(bool)
        has = ~np.isnan(self.n)
        self.first = has.argmax(axis=1)
        self.last = n_months - 1 - has[:, ::-1].argmax(axis=1)

        major = updates[updates["is_major"] & updates["appid"].isin(self.row.index)]
        major_col = pd.PeriodIndex(major["date"], freq="M").asi8 - self.m_min
        keep = (major_col >= 0) & (major_col < n_months)
        mask = np.zeros((len(self.appids), n_months), dtype=int)
        mask[self.row[major["appid"][keep]].to_numpy(), major_col[keep]] = 1
        self.major_cum = np.concatenate([np.zeros((len(self.appids), 1), dtype=int), mask.cumsum(axis=1)], axis=1)

        info = games.set_index("appid").reindex(self.appids)
        self.is_free = info["is_free"].fillna(False).astype(bool).to_numpy()
        self.size = info["histogram_reviews"].to_numpy(dtype=float)
        self.price = info["price_usd"].to_numpy(dtype=float) if "price_usd" in info else np.full(len(self.appids), np.nan)
        self.name = info["name"].to_numpy()
        self._controls = {}

    def col(self, period_ordinal):
        return np.asarray(period_ordinal) - self.m_min

    def majors_between(self, rows, start, end):
        """How many major update months each game has from column start to end (inclusive)."""
        start = np.clip(start, 0, self.major_cum.shape[1] - 1)
        end = np.clip(end + 1, 0, self.major_cum.shape[1] - 1)
        return self.major_cum[rows, end] - self.major_cum[rows, start]

    def covered(self, rows, c, post=POST):
        """The whole window has review data and starts after the game's first (partial) month.
        In the corrected sample the game also needs enough reviews by the baseline month."""
        ok = (self.first[rows] < c - PRE) & (self.last[rows] >= c + post)
        if self.corrected:
            ok &= self.cum[rows, np.clip(c + REF, 0, None)] >= MIN_REVIEWS_BEFORE
        return ok

    def size_at(self, rows, c):
        """Game size for an update in column c: reviews by the baseline month (corrected sample),
        or the review count today (the plan as written)."""
        return self.cum[rows, c + REF] if self.corrected else self.size[rows]

    def controls(self, c):
        """Control games for an update in column c: data for the whole window, no major update nearby."""
        if c not in self._controls:
            rows = np.arange(len(self.appids))
            ok = self.covered(rows, c) & (self.majors_between(rows, c - CLEAN_MONTHS, c + CLEAN_MONTHS) == 0)
            self._controls[c] = rows[ok]
        return self._controls[c]

    def others(self, row, c):
        """Control games for one update, never the update game itself (a big bug fix or a fake
        update isn't a major update, so its own game can be in that month's control pool)."""
        ctrl = self.controls(c)
        return ctrl[ctrl != row]

    def window(self, matrix, rows, c):
        """The 12 month window around column c (one c for all rows, or one c per row)."""
        c = np.asarray(c)
        cols = (c[:, None] if c.ndim else c) + EVENT_TIMES
        return matrix[np.asarray(rows)[:, None], cols]


# Which updates go in each test

def update_month(posts, shift=True):
    """Posting month as a period ordinal, moved to the next month for posts from the 16th on."""
    dates = pd.to_datetime(posts["first_date"] if "first_date" in posts else posts["date"])
    m = pd.PeriodIndex(dates, freq="M").asi8
    return m + (dates.dt.day >= LATE_IN_MONTH).to_numpy() if shift else m


def finish_events(panel, events, label):
    """Keep updates whose game is in the panel and whose whole window has data, first one per game."""
    events = events[events["appid"].isin(panel.row.index)].copy()
    events["row"] = panel.row[events["appid"]].to_numpy()
    events["c"] = panel.col(events["t"])
    rows, c = events["row"].to_numpy(), events["c"].to_numpy()
    ok = panel.covered(rows, c)
    small = ~ok & (panel.first[rows] < c - PRE) & (panel.last[rows] >= c + POST)
    if small.sum():
        print(f"  {label}: {small.sum()} update(s) dropped, game had under {MIN_REVIEWS_BEFORE:,} reviews before it")
    if (~ok & ~small).sum():
        print(f"  {label}: {(~ok & ~small).sum()} update(s) dropped, window starts in the game's first review month")
    return events[ok].reset_index(drop=True)


def first_per_game(events):
    return events.sort_values(["t", "appid"], kind="stable").groupby("appid", as_index=False).head(1).reset_index(drop=True)


def build_event_sets(panel, events, updates, games):
    """Every event list the plan uses, keyed by name."""
    usable = events[events["usable"]].copy()
    usable["t"] = update_month(usable)
    free = usable[~usable["is_launch"] & ~usable["is_dlc"]]
    sets = {
        "main": first_per_game(free),
        "all free updates": free,
        "1.0 launches": first_per_game(usable[usable["is_launch"]]),
        "paid DLC": first_per_game(usable[usable["is_dlc"] & ~usable["is_launch"]]),
        "no late month shift": first_per_game(free.assign(t=update_month(free, shift=False))),
    }

    # Big bug fix and balance updates, the other choice a studio has
    big = updates[updates["update_type"].isin(["bug fix", "balance"])
                  & (updates["n_words"] >= BIG_FIX_WORDS) & (updates["size_vs_game"] >= BIG_FIX_MULTIPLE)
                  & updates["appid"].isin(panel.row.index)].copy()
    big["t"] = update_month(big)
    posted = panel.col(pd.PeriodIndex(pd.to_datetime(big["date"]), freq="M").asi8)
    rows = panel.row[big["appid"]].to_numpy()
    big = big[panel.majors_between(rows, posted - CLEAN_MONTHS, posted + CLEAN_MONTHS) == 0]
    sets["big bug fix / balance"] = first_per_game(big)

    sets = {name: finish_events(panel, ev, name) for name, ev in sets.items()}
    main = sets["main"]
    rows, c = main["row"].to_numpy(), main["c"].to_numpy()
    pre_spike = np.array([panel.spike[r, cc - PRE:cc].any() for r, cc in zip(rows, c)])
    sets["no sale post nearby"] = main[~main["discount_nearby"]].reset_index(drop=True)
    sets["no major update 7 to 12 months before"] = main[~main["major_in_year_before"]].reset_index(drop=True)
    sets["no review bomb before"] = main[~pre_spike].reset_index(drop=True)
    return sets


def segments(panel, main):
    rows, c = main["row"].to_numpy(), main["c"].to_numpy()
    size = panel.size_at(rows, c)
    age = c - panel.first[rows]
    return {
        "Free to play": panel.is_free[rows],
        "Paid": ~panel.is_free[rows],
        "2,000 to 10,000 reviews": size < 10_000,
        "10,000 to 50,000 reviews": (size >= 10_000) & (size < 50_000),
        "50,000 to 200,000 reviews": size >= 50_000,
        "Update during Early Access": main["before_store_release"].to_numpy(),
        "Game under 2 years old": age < 24,
        "Game 2+ years old": age >= 24,
    }


# The two estimators

def stacked_ols(panel, events, y=None, matched=False):
    """The plan's main model. Each update gets its own stack (the update game plus its control
    games over the 12 month window) with game and calendar month fixed effects inside the stack.
    One coefficient per month except the baseline. Standard errors clustered by game."""
    y = panel.y if y is None else y
    K = len(REGRESSORS)
    xtx, xty = np.zeros((K, K)), np.zeros(K)
    stacks = []
    for row, c in zip(events["row"].to_numpy(), events["c"].to_numpy()):
        ctrl = matched_controls(panel, row, c) if matched else panel.controls(c)
        ctrl = ctrl[ctrl != row]
        if len(ctrl) < 10:
            continue
        units = np.concatenate([[row], ctrl])
        stacks.append((units, c))
        Yd, Xd = demeaned(panel.window(y, units, c), len(units))
        xtx += np.einsum("kut,lut->kl", Xd, Xd)
        xty += np.einsum("kut,ut->k", Xd, Yd)
    beta = np.linalg.solve(xtx, xty)

    scores = np.zeros((len(panel.appids), K))
    for units, c in stacks:
        Yd, Xd = demeaned(panel.window(y, units, c), len(units))
        resid = Yd - np.einsum("k,kut->ut", beta, Xd)
        np.add.at(scores, units, np.einsum("kut,ut->uk", Xd, resid))
    used = np.abs(scores).sum(axis=1) > 0
    g = used.sum()
    bread = np.linalg.inv(xtx)
    meat = scores[used].T @ scores[used] * g / (g - 1)
    return {"beta": pd.Series(beta, index=REGRESSORS), "vcov": bread @ meat @ bread,
            "n_events": len(stacks), "n_games": int(g)}


def demeaned(Y, n_units):
    """Two way demeaning inside a stack, for the outcome and the update game's month dummies."""
    T = Y.shape[1]
    Yd = Y - Y.mean(axis=1, keepdims=True) - Y.mean(axis=0, keepdims=True) + Y.mean()
    Xd = np.zeros((len(REGRESSORS), n_units, T))
    for j, k in enumerate(REGRESSORS):
        Xd[j, 0, POS[k]] = 1
    Xd -= Xd.mean(axis=2, keepdims=True)
    Xd -= Xd.mean(axis=1, keepdims=True)
    return Yd, Xd


def matched_controls(panel, row, c):
    """Controls from the same size tier, price model and age band as the update game."""
    ctrl = panel.controls(c)
    tier = np.digitize(panel.size_at(np.arange(len(panel.appids)), c), [10_000, 50_000])
    young = (c - panel.first) < 24
    same = (tier[ctrl] == tier[row]) & (panel.is_free[ctrl] == panel.is_free[row]) & (young[ctrl] == young[row])
    return ctrl[same]


def event_paths(panel, events, y=None):
    """Simple version for checks: each update's difference in differences path against the average
    of its control games. Averaging these gives almost exactly the stacked regression's answer."""
    y = panel.y if y is None else y
    paths = []
    for row, c in zip(events["row"].to_numpy(), events["c"].to_numpy()):
        treated = panel.window(y, [row], c)[0]
        ctrl_mean = panel.window(y, panel.others(row, c), c).mean(axis=0)
        paths.append((treated - treated[POS[REF]]) - (ctrl_mean - ctrl_mean[POS[REF]]))
    return np.array(paths)


# Turning estimates into tests

def combo(fit, weights):
    """A weighted sum of month coefficients with its standard error, z, p and 95% CI."""
    a = np.array([weights.get(k, 0) for k in REGRESSORS])
    est = float(a @ fit["beta"].to_numpy())
    se = float(np.sqrt(a @ fit["vcov"] @ a))
    return test_row(est, se)


def test_row(est, se):
    if not se > 0:  # the baseline month is 0 by definition, so it has no test
        return {"effect": est, "se": se, "z": np.nan, "p": np.nan, "ci_low": est, "ci_high": est}
    z = est / se
    p = math.erfc(abs(z) / math.sqrt(2))   # two sided; stays accurate for very large z
    return {"effect": est, "se": se, "z": z, "p": p, "ci_low": est - 1.96 * se, "ci_high": est + 1.96 * se}


def average_after(fit):
    return combo(fit, {k: 1 / len(AFTER) for k in AFTER})


def pre_trend(fit):
    """Joint Wald test that months 3 to 6 before the update are all zero (4 degrees of freedom)."""
    idx = [REGRESSORS.index(k) for k in PRE_TREND_TIMES]
    b = fit["beta"].to_numpy()[idx]
    w = float(b @ np.linalg.inv(fit["vcov"][np.ix_(idx, idx)]) @ b)
    return {"wald": w, "p": float(np.exp(-w / 2) * (1 + w / 2))}  # chi-square survival, 4 df


def clustered_mean(values, clusters, weights=None):
    """Mean (or weighted mean) with a standard error clustered by game."""
    values = np.asarray(values, dtype=float)
    w = np.ones_like(values) if weights is None else np.asarray(weights, dtype=float)
    est = (w * values).sum() / w.sum()
    by_game = pd.Series(w * (values - est)).groupby(np.asarray(clusters)).sum()
    g = len(by_game)
    se = np.sqrt((by_game ** 2).sum() * g / (g - 1)) / w.sum()
    return test_row(est, se)


def percent(log_effect):
    return np.expm1(log_effect)


# The checks around the main test

def balance(panel, events):
    """Did update games and control games look alike before the update? Standardized differences."""
    def features(rows, c):
        pre = panel.window(panel.y, rows, c)[:, :POS[REF] + 1].mean(axis=1)   # months 6 to 2 before
        return pd.DataFrame({"log game size (reviews)": np.log(panel.size_at(rows, c)),
                             "free to play": panel.is_free[rows].astype(float),
                             "game age (months)": c - panel.first[rows],
                             "log reviews per month, months 6 to 2 before": pre})
    treated = features(events["row"].to_numpy(), events["c"].to_numpy())
    ctrl_means, ctrl_all = [], []
    for c in events["c"].to_numpy():
        f = features(panel.controls(c), c)
        ctrl_means.append(f.mean())
        ctrl_all.append(f.sample(min(len(f), 50), random_state=SEED))
    ctrl_mean = pd.concat(ctrl_means, axis=1).mean(axis=1)
    ctrl_var = pd.concat(ctrl_all).var()
    sd = np.sqrt((treated.var() + ctrl_var) / 2)
    out = pd.DataFrame({"update games": treated.mean(), "control games": ctrl_mean,
                        "standardized difference": (treated.mean() - ctrl_mean) / sd})
    out["flagged"] = out["standardized difference"].abs() > SMD_FLAG
    return out


def fake_updates(panel, events, rng, unique=False, tries=50):
    """One fake update per real one, in the same calendar month, picked at random from that month's
    control games. A game can be picked more than once; standard errors are clustered by game so
    that's fine. Making each game unique skews the picks toward younger games (older games are
    eligible in more months, so they get used up), which put game age off by about 0.1 standardized
    difference. unique=True is only for the injected effect check, where a repeat would stack bumps."""
    rows, cs, seen = [], [], set()
    for c in rng.permutation(events["c"].to_numpy()):
        pool = panel.controls(c)
        for _ in range(tries if unique else 1):
            pick = pool[rng.integers(len(pool))]
            if pick not in seen:
                if unique:
                    seen.add(pick)
                rows.append(pick)
                cs.append(c)
                break
    return pd.DataFrame({"row": rows, "c": cs, "appid": panel.appids[rows]})


def placebo(panel, events, runs=N_PLACEBO, effect=0.0, seed=SEED):
    """A/A test: fake update months for games with no major update nearby, run through the same
    test. Uses the same calendar months as the real updates. With effect > 0 a known bump is added
    to the fake updates first, to check the code finds what was put in."""
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(runs):
        fake = fake_updates(panel, events, rng)
        paths = event_paths(panel, fake)
        paths[:, [POS[k] for k in AFTER]] += effect
        res = clustered_mean(paths[:, [POS[k] for k in AFTER]].mean(axis=1), fake["appid"])
        out.append({"effect": res["effect"], "se": res["se"], "p": res["p"], "n": len(fake)})
    return pd.DataFrame(out)


def injected_effect_check(panel, events, effect=0.10, seed=SEED):
    """Put a known bump (log 0.10, about +10%) into fake updates in the review data itself, then run
    the full stacked regression with and without it. The difference should be about 0.10."""
    fake = fake_updates(panel, events, np.random.default_rng(seed), unique=True)
    y = panel.y.copy()
    for row, c in zip(fake["row"], fake["c"]):
        y[row, c:c + POST + 1] += effect
    with_bump = average_after(stacked_ols(panel, fake, y=y))
    without = average_after(stacked_ols(panel, fake))
    return {"put in": effect, "found": with_bump["effect"] - without["effect"],
            "fake updates": len(fake), "estimate without the bump": without["effect"]}


def detrended(panel, events, paths=None):
    """If the before-update test fails: take out each update's own straight line trend, fit on
    months 6 to 2 before, then average the 6 months from the update on. Pass paths to detrend
    something other than the main comparison (e.g. the balance adjusted paths)."""
    paths = event_paths(panel, events) if paths is None else paths
    k = np.array([t for t in EVENT_TIMES if t <= REF])
    idx = [POS[t] for t in k]
    X = np.column_stack([np.ones(len(k)), k])
    coef = np.linalg.lstsq(X, paths[:, idx].T, rcond=None)[0]
    trend = np.column_stack([np.ones(len(EVENT_TIMES)), EVENT_TIMES]) @ coef
    adjusted = (paths - trend.T)[:, [POS[t] for t in AFTER]].mean(axis=1)
    return clustered_mean(adjusted, events["appid"])


def share_positive(panel, events):
    """Secondary and guardrail: change in % positive, update month and 5 after vs the baseline
    month, against the control games. Each update is weighted by its review counts (inverse of the
    sampling variance) so a month with 5 reviews can't swing it."""
    after = [POS[k] for k in AFTER]
    d, w, clusters = [], [], []
    for row, c, appid in zip(events["row"], events["c"], events["appid"]):
        ctrl = panel.others(row, c)
        n_t, up_t = panel.window(panel.n, [row], c)[0], panel.window(panel.up, [row], c)[0]
        n_c, up_c = panel.window(panel.n, ctrl, c).sum(axis=0), panel.window(panel.up, ctrl, c).sum(axis=0)
        n_ref, n_post = n_t[POS[REF]], n_t[after].sum()
        if n_ref == 0 or n_post == 0:
            continue
        treated = up_t[after].sum() / n_post - up_t[POS[REF]] / n_ref
        control = up_c[after].sum() / n_c[after].sum() - up_c[POS[REF]] / n_c[POS[REF]]
        d.append(treated - control)
        w.append(1 / (1 / n_ref + 1 / n_post))
        clusters.append(appid)
    res = clustered_mean(d, clusters, w)
    res["n"] = len(d)
    return res


def mde(panel, n_events, alpha=ALPHA, power=0.8):
    """Smallest effect each test can catch, from game months with no major update within a year.
    Same method as the plan: spread of (average of the next 6 months minus 2 months before), with
    the calendar month taken out."""
    rows = np.arange(len(panel.appids))
    diffs, months = [], []
    for c in range(PRE + 1, panel.y.shape[1] - POST):
        ok = panel.covered(rows, c) & (panel.majors_between(rows, c - 12, c + 12) == 0)
        if ok.sum() < 2:
            continue
        w = panel.window(panel.y, rows[ok], c)
        diffs.append(w[:, [POS[k] for k in AFTER]].mean(axis=1) - w[:, POS[REF]])
        months.append(np.full(ok.sum(), c))
    d = pd.Series(np.concatenate(diffs))
    d = d - d.groupby(np.concatenate(months)).transform("mean")
    mult = NORMAL.inv_cdf(1 - alpha / 2) + NORMAL.inv_cdf(power)
    return {"sd": float(d.std()), "n_windows": len(d), "mde_log": mult * d.std() / np.sqrt(n_events)}


def extra_reviews(panel, events, log_effect):
    """Extra reviews each update brought in its 6 months, built from what actually happened: if the
    update raised log(reviews + 1) by log_effect, then without it each month would have had
    (reviews + 1) / exp(log_effect) - 1."""
    after = panel.window(panel.n, events["row"].to_numpy(), events["c"].to_numpy())[:, [POS[k] for k in AFTER]]
    return ((after + 1) * -np.expm1(-log_effect)).sum(axis=1)


def revenue(panel, events, effect_row, price_share=1.0):
    """Extra reviews, sales and studio revenue per update for paid games, at each sales per review
    ratio. price_share 1.0 is full price; 0.5 assumes the average sale happened at half price.
    Each column is a median over games, so revenue isn't exactly sales x median price."""
    rows, c = events["row"].to_numpy(), events["c"].to_numpy()
    base = panel.window(panel.n, rows, c)[:, :POS[REF] + 1].mean(axis=1)   # months 6 to 2 before
    price = panel.price[rows] * price_share
    keep = ~np.isnan(price) & (price > 0)
    out = []
    for label, eff in [("estimate", effect_row["effect"]), ("95% CI low", effect_row["ci_low"]),
                       ("95% CI high", effect_row["ci_high"])]:
        extra = extra_reviews(panel, events, eff)[keep]
        for ratio in SALES_PER_REVIEW:
            out.append({"effect": label, "sales_per_review": ratio,
                        "median_extra_reviews": np.median(extra),
                        "median_extra_sales": np.median(extra * ratio),
                        "median_revenue_usd": np.median(extra * ratio * price[keep] * STUDIO_SHARE),
                        "games_with_price": int(keep.sum())})
    return pd.DataFrame(out), float(np.median(panel.price[rows][keep])), float(np.median(base[keep]))


# Exploratory, not tests. Listed in the plan before any results so they can't be picked afterwards.

LONG_POST = 11                   # "does it last": out to 11 months after the update


def long_run(panel, events, post=LONG_POST):
    """Does the bump last? Each update's difference in differences path out to 11 months after,
    for updates with no other major update in that time, against control games that stay clean
    for the whole window. Simple per update version, clustered by game."""
    times = np.arange(-PRE, post + 1)
    rows_all = np.arange(len(panel.appids))
    ref = int(np.where(times == REF)[0][0])
    paths, clusters, cache = [], [], {}
    for row, c, appid in zip(events["row"], events["c"], events["appid"]):
        if panel.last[row] < c + post or panel.majors_between(row, c + 1, c + post) > 0:
            continue
        if c not in cache:
            ok = panel.covered(rows_all, c, post) & \
                 (panel.majors_between(rows_all, c - CLEAN_MONTHS, c + post) == 0)
            cache[c] = rows_all[ok]
        treated = panel.y[row, c + times]
        ctrl = panel.y[cache[c][cache[c] != row][:, None], c + times].mean(axis=0)
        paths.append((treated - treated[ref]) - (ctrl - ctrl[ref]))
        clusters.append(appid)
    paths = np.array(paths)
    out = pd.DataFrame([clustered_mean(paths[:, i], clusters) for i in range(len(times))],
                       index=pd.Index(times, name="months from update"))
    out["percent"] = percent(out["effect"])
    out.attrs["updates"] = len(paths)
    return out


def by_update_size(panel, events, updates):
    """Does a bigger update bring more? Updates split by how many "Added/New" lines the post
    lists, each group run through the main model. About a third list none (often the post is
    written as paragraphs), so that's its own group and the rest split at 6, about their median,
    instead of equal thirds that would cut through a pile of ties at 0."""
    added = events["gid"].map(updates.drop_duplicates("gid").set_index("gid")["n_add_lines"]).fillna(0)
    group = pd.cut(added, [-1, 0, 5, np.inf], labels=["no added lines", "1 to 5 added lines", "6+ added lines"])
    rows = {}
    for label in group.cat.categories:
        sub = events[(group == label).to_numpy()]
        res = average_after(stacked_ols(panel, sub))
        rows[label] = {"updates": len(sub), "median added lines": added[group == label].median(),
                       "percent": percent(res["effect"]), "ci_low": percent(res["ci_low"]),
                       "ci_high": percent(res["ci_high"]), "p": res["p"]}
    return pd.DataFrame(rows).T


def predictors(panel, events, updates):
    """What goes with a bigger bump? Each update's own effect (simple per update version) regressed
    on its features. Descriptive only: features aren't randomized and each single update's effect
    is noisy. Numeric features are scaled to 1 standard deviation, yes/no features are 0 or 1."""
    paths = event_paths(panel, events)
    effect = paths[:, [POS[k] for k in AFTER]].mean(axis=1)
    post = updates.drop_duplicates("gid").set_index("gid")
    rows, c = events["row"].to_numpy(), events["c"].to_numpy()
    numeric = pd.DataFrame({
        "words in the post (log)": np.log(events["gid"].map(post["n_words"]).clip(lower=1)).to_numpy(),
        "added lines (log)": np.log1p(events["gid"].map(post["n_add_lines"]).fillna(0)).to_numpy(),
        "game size in reviews (log)": np.log(panel.size_at(rows, c)),
        "game age in months (log)": np.log(c - panel.first[rows]),
    })
    numeric = (numeric - numeric.mean()) / numeric.std()
    yes_no = pd.DataFrame({
        "free to play": panel.is_free[rows],
        "during Early Access": events["before_store_release"].to_numpy(),
        "major update 7 to 12 months before": events["major_in_year_before"].to_numpy(),
        "sale post nearby": events["discount_nearby"].to_numpy(),
        "October to December": ((c + panel.m_min) % 12 + 1) >= 10,
    }).astype(float)
    X = pd.concat([numeric, yes_no], axis=1)
    return ols_clustered(X, effect, events["appid"].to_numpy())


def ols_clustered(X, y, clusters):
    """Plain OLS with an intercept and standard errors clustered by game."""
    Xm = np.column_stack([np.ones(len(X)), X.to_numpy(dtype=float)])
    bread = np.linalg.inv(Xm.T @ Xm)
    beta = bread @ Xm.T @ y
    scores = pd.DataFrame(Xm * (y - Xm @ beta)[:, None]).groupby(clusters).sum().to_numpy()
    g, n, k = len(scores), len(y), Xm.shape[1]
    vcov = bread @ (scores.T @ scores) @ bread * g / (g - 1) * (n - 1) / (n - k)
    out = pd.DataFrame([test_row(b, s) for b, s in zip(beta, np.sqrt(np.diag(vcov)))],
                       index=["intercept", *X.columns])
    out["percent"] = percent(out["effect"])
    resid = y - Xm @ beta
    out.attrs["r2"] = 1 - (resid ** 2).sum() / ((y - y.mean()) ** 2).sum()
    out.attrs["n"] = n
    return out


# Added after the results. These answer questions the results raised, so the notebook marks them
# as added after the plan. None of them changes the main test.

PERIODS = {"2013 to 2019": (2013, 2019), "2020 to 2022": (2020, 2022), "2023 to 2026": (2023, 2026)}
# Titles that read like a full launch the 1.0 rule missed ("Steam release!", "v1.0.0 released!"):
# a 1.0 version on its own (not 1.0.4 or 1.0.15), or a Steam, PC, official or full release
LAUNCH_LIKE = r"(?i)(?:steam|pc|official|full) release|(?<![\d.])1\.0(?:\.0)*(?![\d.])"


def summarize_paths(paths, clusters):
    """Month by month average of per update paths with a covariance clustered by game. Returns the
    same shape as stacked_ols, so average_after, pre_trend and the plot all work on it."""
    P = np.asarray(paths)[:, [POS[k] for k in REGRESSORS]]
    est = P.mean(axis=0)
    by_game = pd.DataFrame(P - est).groupby(np.asarray(clusters)).sum().to_numpy()
    g, n = len(by_game), len(P)
    vcov = by_game.T @ by_game * g / (g - 1) / n ** 2
    return {"beta": pd.Series(est, index=REGRESSORS), "vcov": vcov, "n_events": n, "n_games": g}


def balance_features(panel, rows, c):
    """The balance check's features, measured before the update: log total reviews, free to play,
    log game age in months, and average log reviews in months 6 to 2 before (month 1 before is left
    out because about half the updates were posted in it)."""
    w = panel.window(panel.y, rows, c)
    return np.column_stack([np.log(panel.size_at(rows, c)), panel.is_free[rows].astype(float),
                            np.log(c - panel.first[rows]), w[:, :POS[REF] + 1].mean(axis=1)])


def adjusted_paths(panel, events):
    """The plan's balance rule: features off by more than 0.1 get added as controls. Done as an
    outcome regression difference in differences. Every control game's change from the baseline
    month is regressed on the balance features, pooled over all stacks with its own intercept per
    stack. Each update game is then compared to what a control game with its own features would
    have done in that same month. With about 1,300 control games per stack the regression part
    is very precise, so the standard error comes from the update games, clustered by game."""
    def change(rows, c):
        w = panel.window(panel.y, rows, c)
        return w - w[:, [POS[REF]]]

    stacks = [(row, c, panel.others(row, c)) for row, c in zip(events["row"].to_numpy(), events["c"].to_numpy())]
    xtx, xty = 0, 0
    for _, c, ctrl in stacks:
        X, D = balance_features(panel, ctrl, c), change(ctrl, c)
        Xd, Dd = X - X.mean(axis=0), D - D.mean(axis=0)
        xtx, xty = xtx + Xd.T @ Xd, xty + Xd.T @ Dd
    beta = np.linalg.solve(xtx, xty)              # features x months
    paths = []
    for row, c, ctrl in stacks:
        X, D = balance_features(panel, ctrl, c), change(ctrl, c)
        expected = D.mean(axis=0) + (balance_features(panel, [row], c)[0] - X.mean(axis=0)) @ beta
        paths.append(change([row], c)[0] - expected)
    return np.array(paths)


def update_effects(panel, events):
    """Each update's own 6 month effect (simple per update version). One update alone is noisy."""
    return event_paths(panel, events)[:, [POS[k] for k in AFTER]].mean(axis=1)


def compare_sets(panel, first, second):
    """Is the first set's 6 month effect different from the second's? Clustered by game, since
    the same game can be in both sets."""
    y = np.concatenate([update_effects(panel, first), update_effects(panel, second)])
    X = pd.DataFrame({"difference": np.r_[np.ones(len(first)), np.zeros(len(second))]})
    clusters = np.concatenate([first["appid"].to_numpy(), second["appid"].to_numpy()])
    return ols_clustered(X, y, clusters).loc["difference"]


def update_year(panel, events):
    return pd.PeriodIndex.from_ordinals(events["c"].to_numpy() + panel.m_min, freq="M").year.to_numpy()


def by_period(panel, events):
    """Has the effect changed over time? The main model run on updates from each period."""
    year = update_year(panel, events)
    rows = {}
    for label, (start, end) in PERIODS.items():
        res = average_after(stacked_ols(panel, events[(year >= start) & (year <= end)]))
        rows[label] = {"updates": int(((year >= start) & (year <= end)).sum()), "percent": percent(res["effect"]),
                       "ci_low": percent(res["ci_low"]), "ci_high": percent(res["ci_high"]), "p": res["p"]}
    return pd.DataFrame(rows).T


def by_size_before(panel, events, edges=(0, 1_000, 2_000, 4_000, 10_000, np.inf)):
    """Effect by how many reviews the game had by the baseline month (simple per update version).
    Used to show the selection problem in the plan's sample."""
    rows, c = events["row"].to_numpy(), events["c"].to_numpy()
    before = panel.cum[rows, c + REF]
    effects = update_effects(panel, events)
    out = {}
    for lo, hi in zip(edges[:-1], edges[1:]):
        k = (before >= lo) & (before < hi)
        res = clustered_mean(effects[k], events["appid"].to_numpy()[k])
        label = f"{lo:,.0f} to {hi:,.0f}" if np.isfinite(hi) else f"{lo:,.0f} or more"
        out[label] = {"updates": int(k.sum()), "percent": percent(res["effect"]),
                      "ci_low": percent(res["ci_low"]), "ci_high": percent(res["ci_high"]), "p": res["p"]}
    return pd.DataFrame(out).T


def placebo_by_growth(panel, events, runs=50, seed=SEED):
    """The selection problem in the A/A test: fake updates in the plan's sample, split by whether
    the fake update game already had MIN_REVIEWS_BEFORE reviews by the baseline month. If picking
    games by today's count is harmless, both groups should show about 0."""
    rng = np.random.default_rng(seed)
    effects, small, clusters = [], [], []
    for _ in range(runs):
        fake = fake_updates(panel, events, rng)
        paths = event_paths(panel, fake)
        effects.append(paths[:, [POS[k] for k in AFTER]].mean(axis=1))
        small.append(panel.cum[fake["row"].to_numpy(), fake["c"].to_numpy() + REF] < MIN_REVIEWS_BEFORE)
        clusters.append(fake["appid"].to_numpy())
    effects, small, clusters = map(np.concatenate, (effects, small, clusters))
    out = {}
    for label, k in [(f"under {MIN_REVIEWS_BEFORE:,} reviews before (got in by growing later)", small),
                     (f"{MIN_REVIEWS_BEFORE:,}+ reviews before", ~small)]:
        res = clustered_mean(effects[k], clusters[k])
        out[label] = {"fake updates": int(k.sum()), "percent": percent(res["effect"]),
                      "ci_low": percent(res["ci_low"]), "ci_high": percent(res["ci_high"]), "p": res["p"]}
    return pd.DataFrame(out).T


def baseline_choices(paths, clusters):
    """How much the answer depends on the baseline month: the 6 month average measured against
    month 2 before (the plan), month 3 before, and the average of months 6 to 3 before."""
    after = paths[:, [POS[k] for k in AFTER]].mean(axis=1)
    rows = {
        "2 months before (the plan)": after - paths[:, POS[REF]],
        "3 months before": after - paths[:, POS[-3]],
        "average of 6 to 3 months before": after - paths[:, [POS[k] for k in PRE_TREND_TIMES]].mean(axis=1),
    }
    out = pd.DataFrame({k: clustered_mean(v, clusters) for k, v in rows.items()}).T
    out["percent"] = percent(out["effect"])
    return out


def correction_interval(effect, se, k, n, sims=100_000, seed=SEED):
    """Effect of a real major update (effect / share really major), with a 95% interval that
    carries both the effect's own uncertainty and the label check's (Jeffreys prior on the share)."""
    rng = np.random.default_rng(seed)
    draws = rng.normal(effect, se, sims) / rng.beta(k + 0.5, n - k + 0.5, sims)
    return percent(effect / (k / n)), percent(np.percentile(draws, 2.5)), percent(np.percentile(draws, 97.5))


def volume_weighted(panel, events):
    """Effect on the total number of reviews, so big games count for more: extra reviews over all
    updates divided by what they'd have had, where each update game's baseline month is grown at
    the same rate as its control games. Standard error clustered by game."""
    d, cf, clusters = [], [], []
    for row, c, appid in zip(events["row"].to_numpy(), events["c"].to_numpy(), events["appid"].to_numpy()):
        ctrl = panel.window(panel.n, panel.others(row, c), c).mean(axis=0)
        mine = panel.window(panel.n, [row], c)[0]
        expected = mine[POS[REF]] * ctrl[[POS[k] for k in AFTER]] / ctrl[POS[REF]]
        d.append(mine[[POS[k] for k in AFTER]].sum() - expected.sum())
        cf.append(expected.sum())
        clusters.append(appid)
    d, cf = np.array(d), np.array(cf)
    ratio = d.sum() / cf.sum()
    by_game = pd.Series(d - ratio * cf).groupby(np.array(clusters)).sum()
    g = len(by_game)
    se = np.sqrt((by_game ** 2).sum() * g / (g - 1)) / cf.sum()
    out = test_row(ratio, se)
    out["extra_reviews"] = float(d.sum())
    return out


def compare_to_rest(panel, events, masks):
    """Is each segment's effect different from the other updates'? Clustered by game."""
    out = {}
    for name, k in masks.items():
        k = np.asarray(k, dtype=bool)
        if k.all() or not k.any():
            continue
        r = compare_sets(panel, events[k], events[~k])
        out[name] = {"difference (log)": r["effect"], "p": r["p"]}
    return pd.DataFrame(out).T


def randomization_p(real, placebo_effects):
    """Share of fake update runs with an effect at least as far from 0 as the real one (counting
    the real one, so the smallest possible answer is 1 / (runs + 1))."""
    far = (np.abs(placebo_effects) >= abs(real)).sum()
    return (far + 1) / (len(placebo_effects) + 1)


# Figures. Same look as src/plot_reviews.py

BLUE, ORANGE = "#257de0", "#f47230"
TEXT, TEXT_2, GRID = "#191919", "#666666", "#e6e6e6"


def _clean(ax):
    ax.grid(axis="y", color=GRID, lw=1)
    for side in ["top", "right", "left"]:
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=TEXT_2, length=0)


def path_arrays(fit, times=EVENT_TIMES):
    """Percent effect and 95% CI for each month of a fit, with the baseline month at 0."""
    regs = list(fit["beta"].index)
    b = np.array([0.0 if t == REF else fit["beta"][t] for t in times])
    se = np.array([0.0 if t == REF else np.sqrt(fit["vcov"][regs.index(t), regs.index(t)]) for t in times])
    return percent(b) * 100, percent(b - 1.96 * se) * 100, percent(b + 1.96 * se) * 100


def plot_event_study(fit, ax=None, color=BLUE, label=None, times=EVENT_TIMES):
    """Month by month effect with its 95% CI. Title and subtitle are added by the notebook.
    Pass ax to draw a second line on the same chart."""
    import matplotlib.pyplot as plt
    times = np.asarray(times)
    pct, low, high = path_arrays(fit, times)
    new = ax is None
    if new:
        fig, ax = plt.subplots(figsize=(9, 5))
        ax.axhline(0, color=TEXT_2, lw=1)
        ax.axvline(-0.5, color=GRID, lw=1, ls="--")
        ax.annotate("baseline", (REF, 0), xytext=(0, -16), textcoords="offset points", ha="center",
                    color=TEXT_2, fontsize=9)
        ax.set_xticks(times, [str(t) if t else "update\nmonth" for t in times])
        ax.set_xlabel("Months from the update", color=TEXT_2)
        ax.set_ylabel("New reviews vs control games (%)", color=TEXT_2)
        _clean(ax)
    ax.fill_between(times, low, high, color=color, alpha=0.15, lw=0)
    ax.plot(times, pct, color=color, lw=2, marker="o", ms=8, mec="white", mew=2, label=label)
    return (ax.figure, ax)


def plot_forest(table, title, subtitle, xlabel="Change in new reviews per month, update month and 5 after (%)"):
    """One row per result: estimate and 95% CI in percent. table needs percent, ci_low, ci_high
    (as fractions) and a group column; groups are drawn top to bottom with a gap between them."""
    import matplotlib.pyplot as plt
    rows, y, ticks, labels = [], 0, [], []
    for group, part in table.groupby("group", sort=False):
        y -= 0.6
        ticks.append(y)
        labels.append(group)
        for name, r in part.iterrows():
            y -= 1
            rows.append((y, r))
            ticks.append(y)
            labels.append(f"   {name}")
        y -= 0.4
    height = 0.36 * len(ticks) + 1.6
    fig, ax = plt.subplots(figsize=(9, height))
    ax.axvline(0, color=TEXT_2, lw=1)
    for yy, r in rows:
        lo, mid, hi = r["ci_low"] * 100, r["percent"] * 100, r["ci_high"] * 100
        ax.plot([lo, hi], [yy, yy], color=BLUE, lw=2, solid_capstyle="round")
        ax.plot(mid, yy, "o", color=BLUE, ms=8, mec="white", mew=2)
        ax.annotate(f"{mid:+.1f}%", (hi, yy), xytext=(6, 0), textcoords="offset points", va="center",
                    fontsize=8.5, color=TEXT)
    ax.set_yticks(ticks, labels)
    ax.tick_params(colors=TEXT_2, length=0)
    for t in ax.get_yticklabels():
        if not t.get_text().startswith("   "):
            t.set_fontweight("bold")
            t.set_color(TEXT)
    ax.set_xlabel(xlabel, color=TEXT_2)
    ax.grid(axis="x", color=GRID, lw=1)
    ax.grid(axis="y", visible=False)
    for side in ["top", "right", "left"]:
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    # Title and subtitle both start at the left edge of the figure, above the row labels
    fig.text(0.02, 1 - 0.15 / height, title, ha="left", va="top", fontsize=13, color=TEXT, fontweight="bold")
    fig.text(0.02, 1 - 0.48 / height, subtitle, ha="left", va="top", fontsize=10, color=TEXT_2)
    fig.tight_layout(rect=[0, 0, 1, 1 - 0.75 / height])
    return fig, ax


def plot_placebo(placebo_effects, real):
    """The fake update effects as a histogram, with the real effect marked."""
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(9, 4))
    ax.hist(percent(np.asarray(placebo_effects)) * 100, bins=25, color="#b3b3b3", edgecolor="white", lw=1)
    ax.axvline(percent(real) * 100, color=BLUE, lw=2)
    ax.annotate(f"real updates\n{percent(real):+.1%}", (percent(real) * 100, ax.get_ylim()[1] * 0.9),
                xytext=(-8, 0), textcoords="offset points", ha="right", va="top", color=TEXT, fontsize=9)
    ax.set_xlabel("Effect found (%)", color=TEXT_2)
    ax.set_ylabel("Fake update runs", color=TEXT_2)
    _clean(ax)
    return fig, ax


def main():
    games = pd.read_csv(DATA / "study_games.csv")
    reviews = pd.read_csv(DATA / "monthly_reviews.csv")
    updates = pd.read_csv(DATA / "updates.csv", dtype={"gid": str}, parse_dates=["date"])
    events = pd.read_csv(DATA / "major_update_events.csv", dtype={"gid": str})
    panel = Panel(reviews, games, updates)
    sets = build_event_sets(panel, events, updates, games)
    for name, ev in sets.items():
        print(f"  {name}: {len(ev):,} updates in {ev['appid'].nunique():,} games")
    if "--counts" in sys.argv:  # counts and power only, used to update the plan before testing
        for name in ["main", "1.0 launches", "paid DLC", "big bug fix / balance"]:
            m = mde(panel, len(sets[name]))
            print(f"  MDE {name}: {percent(m['mde_log']):.1%} (sd {m['sd']:.3f}, {m['n_windows']:,} windows)")
        seg = segments(panel, sets["main"])
        for name, mask in seg.items():
            m = mde(panel, int(mask.sum()), alpha=SEGMENT_ALPHA)
            print(f"  {name}: {int(mask.sum())} updates, MDE {percent(m['mde_log']):.1%}")
        return
    print("Run the tests from notebooks/03_event_study.ipynb")


if __name__ == "__main__":
    main()
