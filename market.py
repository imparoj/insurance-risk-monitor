"""Refresh data/market.csv: latest value and post-2000 peak of each FRED series used for calibration."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from urllib.request import urlopen

import pandas as pd

SERIES = {
    "DGS10": "10Y Treasury yield, %",
    "BAA10Y": "Moody's Baa yield minus 10Y Treasury, %",
    "DRCCLACBS": "Credit card delinquency rate, all commercial banks, %",
    "DRCRELEXFACBS": "CRE loan delinquency rate (ex farmland), all commercial banks, %",
    "DRBLACBS": "Business loan delinquency rate, all commercial banks, %",
}


def summarise(series):
    with urlopen(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}", timeout=30) as r:
        s = pd.read_csv(BytesIO(r.read()), index_col=0, na_values=".").iloc[:, 0].dropna()
    s = s[s.index >= "2000-01-01"]
    return dict(series=series, description=SERIES[series], latest_date=s.index[-1], latest=s.iloc[-1],
                peak_date=s.idxmax(), peak=s.max())


if __name__ == "__main__":
    with ThreadPoolExecutor() as pool:
        df = pd.DataFrame(pool.map(summarise, SERIES))
    df.to_csv("data/market.csv", index=False)
    print(df.to_string(index=False))
