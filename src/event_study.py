"""Stacked event study: do major free updates bring a Steam game more new reviews? Follows ANALYSIS_PLAN.md."""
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
STUDIO_SHARE = 0.70              # Steam keeps 30%

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "processed"
RESULTS = ROOT / "reports" / "event_study_results.csv"

POS = {k: i for i, k in enumerate(EVENT_TIMES)}       # event month -> column in a window
REGRESSORS = [k for k in EVENT_TIMES if k != REF]     # one coefficient per month except the baseline
AFTER = [k for k in EVENT_TIMES if k >= 0]
NORMAL = NormalDist()


class Panel:
    """Every game's monthly reviews as game x month arrays, plus where its major updates are."""

    def __init__(self, reviews, games, updates):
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

    def covered(self, rows, c):
        """The whole window has review data and starts after the game's first (partial) month."""
        return (self.first[rows] < c - PRE) & (self.last[rows] >= c + POST)

    def controls(self, c):
        """Control games for an update in column c: data for the whole window, no major update nearby."""
        if c not in self._controls:
            rows = np.arange(len(self.appids))
            ok = self.covered(rows, c) & (self.majors_between(rows, c - CLEAN_MONTHS, c + CLEAN_MONTHS) == 0)
            self._controls[c] = rows[ok]
        return self._controls[c]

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
    ok = panel.covered(events["row"].to_numpy(), events["c"].to_numpy())
    if (~ok).sum():
        print(f"  {label}: {(~ok).sum()} update(s) dropped, window starts in the game's first review month")
    return events[ok].reset_index(drop=True)


def first_per_game(events):
    return events.sort_values("t").groupby("appid", as_index=False).head(1).reset_index(drop=True)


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
    size = panel.size[rows]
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
    tier = np.digitize(panel.size, [10_000, 50_000])
    young = (c - panel.first) < 24
    same = (tier[ctrl] == tier[row]) & (panel.is_free[ctrl] == panel.is_free[row]) & (young[ctrl] == young[row])
    return ctrl[same]


def event_paths(panel, events, y=None, exclude_self=False):
    """Simple version for checks: each update's difference in differences path against the average
    of its control games. Averaging these gives almost exactly the stacked regression's answer."""
    y = panel.y if y is None else y
    paths = []
    for row, c in zip(events["row"].to_numpy(), events["c"].to_numpy()):
        ctrl = panel.controls(c)
        treated = panel.window(y, [row], c)[0]
        ctrl_sum = panel.window(y, ctrl, c).sum(axis=0)
        n = len(ctrl)
        if exclude_self and row in set(ctrl):
            ctrl_sum, n = ctrl_sum - treated, n - 1
        ctrl_mean = ctrl_sum / n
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
    p = 2 * (1 - NORMAL.cdf(abs(z)))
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
        pre = panel.window(panel.y, rows, c)[:, :PRE].mean(axis=1)
        return pd.DataFrame({"log total reviews": np.log(panel.size[rows]),
                             "free to play": panel.is_free[rows].astype(float),
                             "game age (months)": c - panel.first[rows],
                             "log reviews per month, 6 months before": pre})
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
        paths = event_paths(panel, fake, exclude_self=True)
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


def detrended(panel, events):
    """If the before-update test fails: take out each update's own straight line trend, fit on
    months 6 to 2 before, then average the 6 months from the update on."""
    paths = event_paths(panel, events)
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
        ctrl = panel.controls(c)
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


def revenue(panel, events, effect_row):
    """Extra reviews and studio revenue per update for paid games, at each sales per review ratio."""
    rows, c = events["row"].to_numpy(), events["c"].to_numpy()
    base = panel.window(panel.n, rows, c)[:, :POS[REF] + 1].mean(axis=1)   # months 6 to 2 before
    price = panel.price[rows]
    keep = ~np.isnan(price) & (price > 0)
    out = []
    for label, eff in [("estimate", effect_row["effect"]), ("95% CI low", effect_row["ci_low"]),
                       ("95% CI high", effect_row["ci_high"])]:
        extra = len(AFTER) * (base[keep] + 1) * percent(eff)
        for ratio in SALES_PER_REVIEW:
            out.append({"effect": label, "sales_per_review": ratio,
                        "median_extra_reviews": np.median(extra),
                        "median_extra_sales": np.median(extra * ratio),
                        "median_revenue_usd": np.median(extra * ratio * price[keep] * STUDIO_SHARE),
                        "games_with_price": int(keep.sum())})
    return pd.DataFrame(out), float(np.median(price[keep])), float(np.median(base[keep]))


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
            ok = (panel.first < c - PRE) & (panel.last >= c + post) & \
                 (panel.majors_between(rows_all, c - CLEAN_MONTHS, c + post) == 0)
            cache[c] = rows_all[ok]
        treated = panel.y[row, c + times]
        ctrl = panel.y[cache[c][:, None], c + times].mean(axis=0)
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
        "total reviews (log)": np.log(panel.size[rows]),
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


# Figure

def plot_event_study(fit):
    """Month by month effect with its 95% CI. Title and subtitle are added by the notebook."""
    import matplotlib.pyplot as plt
    BLUE, TEXT_2, GRID = "#257de0", "#666666", "#e6e6e6"
    k = np.array(EVENT_TIMES)
    b = np.array([0.0 if t == REF else fit["beta"][t] for t in k])
    se = np.array([0.0 if t == REF else np.sqrt(fit["vcov"][REGRESSORS.index(t), REGRESSORS.index(t)]) for t in k])
    pct, low, high = percent(b) * 100, percent(b - 1.96 * se) * 100, percent(b + 1.96 * se) * 100

    fig, ax = plt.subplots(figsize=(9, 5))
    ax.axhline(0, color=TEXT_2, lw=1)
    ax.axvline(-0.5, color=GRID, lw=1, ls="--")
    ax.fill_between(k, low, high, color=BLUE, alpha=0.15, lw=0)
    ax.plot(k, pct, color=BLUE, lw=2, marker="o", ms=8, mec="white", mew=2)
    ax.annotate("baseline", (REF, 0), xytext=(0, -16), textcoords="offset points", ha="center",
                color=TEXT_2, fontsize=9)
    ax.set_xticks(k, [str(t) if t else "update\nmonth" for t in k])
    ax.set_xlabel("Months from the update", color=TEXT_2)
    ax.set_ylabel("New reviews vs control games (%)", color=TEXT_2)
    ax.grid(axis="y", color=GRID, lw=1)
    for side in ["top", "right", "left"]:
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=TEXT_2, length=0)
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
