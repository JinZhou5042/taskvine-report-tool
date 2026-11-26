from taskvine_report.vine_report.request_context import get_run_snapshot
from taskvine_report.utils import *
from flask import current_app
from taskvine_report.vine_report.chart_errors import ChartBuildError


def _empty_file_transferred_size_payload():
    x_domain = get_current_time_domain()
    y_domain = [0, 1]
    return {
        'points': [],
        'x_domain': x_domain,
        'y_domain': y_domain,
        'x_tick_values': compute_linear_tick_values(x_domain),
        'y_tick_values': compute_linear_tick_values(y_domain),
        'x_tick_formatter': d3_time_formatter(),
        'y_tick_formatter': d3_size_formatter("MB")
    }

@check_and_reload_data()
def get_file_transferred_size(args):
    try:
        df = read_csv_frame(get_run_snapshot().csv_file_file_transferred_size)

        if 'time' not in df.columns:
            get_run_snapshot().log_info(
                "file_transferred_size.csv missing time column, returning empty payload"
            )
            return (_empty_file_transferred_size_payload())

        if 'cumulative_size_mb' in df.columns:
            points, unit = extract_size_points_from_df(df, 'time', 'cumulative_size_mb')
        elif 'delta_size_mb' in df.columns:
            # Backward compatibility for datasets that only contain per-time delta values.
            tmp = cumulative_size_frame(df)
            points, unit = extract_size_points_from_df(tmp, 'time', 'cumulative_size_mb')
        else:
            get_run_snapshot().log_info(
                "file_transferred_size.csv missing cumulative/delta size columns, returning empty payload"
            )
            return (_empty_file_transferred_size_payload())
        
        x_domain = get_current_time_domain()
        y_domain = extract_y_range_from_points(points)

        return ({
            'points': downsample_points(points, target_point_count=current_app.config["DOWNSAMPLE_POINTS"]),
            'x_domain': x_domain,
            'y_domain': y_domain,
            'x_tick_values': compute_linear_tick_values(x_domain),
            'y_tick_values': compute_linear_tick_values(y_domain),
            'x_tick_formatter': d3_time_formatter(),
            'y_tick_formatter': d3_size_formatter(unit)
        })
    except Exception as e:
        get_run_snapshot().log_error(f"Error in get_file_transferred_size: {e}")
        raise ChartBuildError(str(e)) from e
