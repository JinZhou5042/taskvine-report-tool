from taskvine_report.vine_report.request_context import get_run_snapshot
from taskvine_report.utils import *
from flask import current_app
from taskvine_report.vine_report.chart_errors import ChartBuildError


@check_and_reload_data()
def get_worker_concurrency(args):
    try:
        df = read_csv_frame(get_run_snapshot().csv_file_worker_concurrency)
        points = extract_points_from_df(df, 'time', 'Active Workers (count)')
        
        x_domain = get_current_time_domain()
        y_domain = extract_y_range_from_points(points)

        return ({
            'points': downsample_points(points, target_point_count=current_app.config["DOWNSAMPLE_POINTS"]),
            'x_domain': x_domain,
            'y_domain': y_domain,
            'x_tick_values': compute_linear_tick_values(x_domain),
            'y_tick_values': compute_linear_tick_values(y_domain),
            'x_tick_formatter': d3_time_formatter(),
            'y_tick_formatter': d3_int_formatter()
        })
    except Exception as e:
        get_run_snapshot().log_error(f"Error in get_worker_concurrency: {e}")
        raise ChartBuildError(str(e)) from e

