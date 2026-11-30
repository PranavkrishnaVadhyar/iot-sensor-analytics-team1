import pandas as pd
import numpy as np


sensor = ["co", "humidity", "lpg", "smoke", "temp"]
event = ["light", "motion"]
required = ["ts", "device"] + sensor + event
zscore_columns = ["co", "temp", "humidity"]


def minmax_scale(values):
    minimum = np.min(values)
    maximum = np.max(values)

    if maximum == minimum:
        raise ValueError("Cannot scale because all values are the same")

    result = (values - minimum) / (maximum - minimum)
    return result


class IoTSensorAnalyzer:

    def __init__(self):
        self.raw_data = None
        self.is_loaded = False

    def load_data(self, path):

        try:
            data = pd.read_csv(path)
        except pd.errors.EmptyDataError:
            raise ValueError("The telemetry file has no rows.")

        missing = set(required) - set(data.columns)

        if missing:
            raise ValueError(f"Missing columns: {sorted(missing)}")

        if data.empty:
            raise ValueError("The telemetry file has no rows.")

        data = data[required].copy()

        for column in ["ts"] + sensor:
            try:
                data[column] = pd.to_numeric(data[column], errors="raise")
            except (TypeError, ValueError):
                raise ValueError(f"Column '{column}' must be numeric.")

            if data[column].isin([float("inf"), float("-inf")]).any():
                raise ValueError(f"Column '{column}' contains infinite values.")

        devices = data["device"].str.strip()

        if devices.isna().any() or devices.eq("").any():
            raise ValueError("Every row must have a device ID.")

        data["device"] = devices

        for column in event:
            values = data[column].astype("string").str.strip().str.lower()

            invalid = values.notna() & ~values.isin(["true", "false"])

            if invalid.any():
                raise ValueError(f"Column '{column}' must contain true/false.")

            data[column] = values.map({"true": True, "false": False}).astype("boolean")

        data["datetime"] = pd.to_datetime(data["ts"], unit="s", utc=True, errors="coerce")

        if data["datetime"].isna().any():
            raise ValueError("Column 'ts' must contain valid Unix seconds.")

        self.raw_data = data
        self.is_loaded = True

    def require_loaded(self):
        if not self.is_loaded:
            raise ValueError("No data loaded. Call load_data() first.")

    def get_overview(self):
        self.require_loaded()

        overview = {
            "total_readings": len(self.raw_data),
            "number_of_devices": self.raw_data["device"].nunique(),
            "start_time_utc": self.raw_data["datetime"].min(),
            "end_time_utc": self.raw_data["datetime"].max(),
            "duplicate_rows": int(self.raw_data.duplicated(subset=required).sum())
        }

        return pd.Series(overview, name="overview")

    def get_missing_values(self):
        self.require_loaded()

        missing = self.raw_data[required].isna().sum()
        return missing.rename("missing_count")

    def get_summary_stats(self):
        self.require_loaded()

        result = self.raw_data[sensor].agg(["count", "mean", "min", "max", "std"])
        return result

    def compute_zscores(self):
        self.require_loaded()

        values = self.raw_data[zscore_columns]

        means = values.mean()
        stds = values.std(ddof=0)

        stds = stds.replace(0, float("nan"))

        result = (values - means) / stds
        result = result.add_suffix("_zscore")

        return result

    def get_device_summary(self):
        self.require_loaded()

        result = self.raw_data.groupby("device")[sensor].agg(
            ["count", "mean", "min", "max"]
        )

        return result

    def compute_event_percentages(self, by_device=False):
        self.require_loaded()

        if by_device:
            result = self.raw_data.groupby("device")[event].mean()
            result = result * 100
            result = result.rename(columns=lambda x: x + "_percentage")
        else:
            result = self.raw_data[event].mean()
            result = result * 100
            result = result.rename(lambda x: x + "_percentage")

        return result

    def minmax_scale_channel(self, column):
        self.require_loaded()

        if column not in sensor:
            raise ValueError(
                f"Unknown sensor {column}. Valid choices: {', '.join(sensor)}."
            )

        values = self.raw_data[column].to_numpy(dtype=float)

        return minmax_scale(values)

    def describe_array(self, column):
        self.require_loaded()

        if column not in sensor:
            raise ValueError(
                f"Unknown sensor {column}. Valid choices: {', '.join(sensor)}."
            )

        values = self.raw_data[column].to_numpy(dtype=float)

        result = {
            "shape": values.shape,
            "nbytes": values.nbytes,
            "dtype": str(values.dtype),
            "C_CONTIGUOUS": values.flags["C_CONTIGUOUS"],
            "F_CONTIGUOUS": values.flags["F_CONTIGUOUS"],
            "OWNDATA": values.flags["OWNDATA"]
        }

        return result

    def isolate_multichannel_anomalies(self, threshold=3.0):
        self.require_loaded()

        co = self.raw_data["co"].to_numpy(dtype=float)
        temp = self.raw_data["temp"].to_numpy(dtype=float)
        humidity = self.raw_data["humidity"].to_numpy(dtype=float)

        co_mean = np.mean(co)
        co_std = np.std(co)

        temp_mean = np.mean(temp)
        temp_std = np.std(temp)

        hum_mean = np.mean(humidity)
        hum_std = np.std(humidity)

        if co_std == 0 or temp_std == 0 or hum_std == 0:
            raise ValueError(
                "CO, temperature, and humidity must each have nonzero standard deviation."
            )

        z_co = (co - co_mean) / co_std
        z_temp = (temp - temp_mean) / temp_std
        z_hum = (humidity - hum_mean) / hum_std

        co_mask = np.abs(z_co) > threshold
        temp_mask = np.abs(z_temp) > threshold
        hum_mask = np.abs(z_hum) > threshold

        all_three = co_mask & temp_mask & hum_mask

        at_least_two = (
            (co_mask & temp_mask)
            | (co_mask & hum_mask)
            | (temp_mask & hum_mask)
        )

        any_one = co_mask | temp_mask | hum_mask
        normal = ~any_one

        all_three_indices = set(np.flatnonzero(all_three))
        at_least_two_indices = set(np.flatnonzero(at_least_two))

        co_list = z_co.tolist()
        temp_list = z_temp.tolist()
        hum_list = z_hum.tolist()

        loop_all_three = set()
        loop_at_least_two = set()

        for i in range(len(z_co)):
            count = 0

            if abs(co_list[i]) > threshold:
                count += 1

            if abs(temp_list[i]) > threshold:
                count += 1

            if abs(hum_list[i]) > threshold:
                count += 1

            if count == 3:
                loop_all_three.add(i)

            if count >= 2:
                loop_at_least_two.add(i)

        result = {
            "all_three_count": int(all_three.sum()),
            "at_least_two_count": int(at_least_two.sum()),
            "any_one_count": int(any_one.sum()),
            "normal_count": int(normal.sum()),
            "all_three_indices": all_three_indices,
            "at_least_two_indices": at_least_two_indices,
            "loop_all_three_indices": loop_all_three,
            "loop_at_least_two_indices": loop_at_least_two,
            "all_three_match": all_three_indices == loop_all_three,
            "at_least_two_match": at_least_two_indices == loop_at_least_two
        }

        return result

    def fit_co_ols_model(self):
        self.require_loaded()

        data = self.raw_data[["co", "temp", "humidity"]].dropna()

        y = data["co"].to_numpy(dtype=float)
        temp = data["temp"].to_numpy(dtype=float)
        humidity = data["humidity"].to_numpy(dtype=float)

        x = np.column_stack([np.ones(len(y)), temp, humidity])

        beta_inv = np.linalg.inv(x.T @ x) @ x.T @ y

        beta_lstsq = np.linalg.lstsq(x, y, rcond=None)[0]

        methods_agree = np.allclose(beta_inv, beta_lstsq, rtol=1e-6, atol=0)

        predictions = x @ beta_lstsq

        residuals = y - predictions
        rss = residuals @ residuals

        centered_y = y - y.mean()
        tss = centered_y @ centered_y

        if tss > 0:
            r2 = 1 - rss / tss
        else:
            r2 = np.nan

        result = {
            "b0": float(beta_lstsq[0]),
            "b1": float(beta_lstsq[1]),
            "b2": float(beta_lstsq[2]),
            "r_squared": float(r2),
            "rss": float(rss),
            "methods_agree": bool(methods_agree)
        }

        return result

    def compute_rolling_envelope(self, window="15min", k=2.5):
        self.require_loaded()

        data = self.raw_data.copy()
        data = data.set_index("datetime").sort_index()

        frames = []

        for device in data["device"].unique():
            frame = data.loc[data["device"] == device].copy()

            co = frame["co"]
            rolling = co.rolling(window)

            median = rolling.median()
            q1 = rolling.quantile(0.25)
            q3 = rolling.quantile(0.75)

            iqr = q3 - q1

            spike = (iqr > 0) & ((co - median).abs() > k * iqr)

            frame["co_roll_median"] = median
            frame["co_roll_q1"] = q1
            frame["co_roll_q3"] = q3
            frame["co_roll_iqr"] = iqr
            frame["rolling_iqr_spike"] = spike

            frames.append(frame)

        result = pd.concat(frames).reset_index()

        return result

    def build_co_pivot_table(self, bins, labels):
        self.require_loaded()

        data = self.raw_data.copy()

        data["temp_band"] = pd.cut(data["temp"], bins=bins, labels=labels)
        data["hour"] = data["datetime"].dt.hour

        def p95(values):
            return values.quantile(0.95)

        table = data.pivot_table(
            values="co",
            index=["device", "temp_band"],
            columns="hour",
            aggfunc=["mean", p95],
            margins=True,
            observed=True
        )

        new_columns = []

        for stat, hour in table.columns:
            if hour == "All":
                name = f"co_{stat}_all"
            else:
                name = f"co_{stat}_h{int(hour):02d}"

            new_columns.append(name)

        table.columns = new_columns

        return table

    def rank_gas_spikes_long(self, top_n=10):
        self.require_loaded()

        long_data = self.raw_data.melt(
            id_vars=["ts", "device"],
            value_vars=["co", "lpg", "smoke"],
            var_name="sensor_type",
            value_name="reading"
        )

        long_data["zscore"] = long_data.groupby("sensor_type")["reading"].transform(
            lambda values: (values - values.mean()) / values.std(ddof=0)
        )

        ranked = []

        for sensor_type, group in long_data.groupby("sensor_type", sort=False):
            valid = group.dropna(subset=["zscore"])

            top_values = valid.nlargest(top_n, "zscore")
            ranked.append(top_values)

        result = pd.concat(ranked, ignore_index=True)

        return result

    def get_analysis_data(self):
        self.require_loaded()

        data = self.compute_rolling_envelope(window="15min", k=2.5)

        hours = data["datetime"].dt.hour

        data["day_period"] = np.where(hours.between(6, 17), "Day", "Night")

        return data