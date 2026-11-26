from taskvine_report.vine_report.request_context import get_run_snapshot
from taskvine_report.utils import *
from flask import current_app
from taskvine_report.vine_report.chart_errors import ChartBuildError


def get_task_dependencies(args):
    try:
        df = read_csv_frame(get_run_snapshot().csv_file_task_dependencies)
        points = extract_points_from_df(df, 'Global Index', 'Dependency Count')
        x_domain = extract_x_range_from_points(points)
        y_domain = extract_y_range_from_points(points)

        return ({
            'points': downsample_points(points, target_point_count=current_app.config["DOWNSAMPLE_POINTS"]),
            'x_domain': x_domain,
            'y_domain': y_domain,
            'x_tick_values': compute_linear_tick_values(x_domain),
            'y_tick_values': compute_linear_tick_values(y_domain, round_digits=0, num_ticks=10),
            'x_tick_formatter': d3_int_formatter(),
            'y_tick_formatter': d3_int_formatter()
        })
    except Exception as e:
        get_run_snapshot().log_error(f"Error in get_task_dependencies: {e}")
        raise ChartBuildError(str(e)) from e
