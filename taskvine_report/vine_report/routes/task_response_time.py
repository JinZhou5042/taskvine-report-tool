from taskvine_report.vine_report.request_context import get_run_snapshot
from taskvine_report.utils import *
from flask import current_app
from taskvine_report.vine_report.chart_errors import ChartBuildError


@check_and_reload_data()
def get_task_response_time(args):
    try:
        df = read_csv_frame(get_run_snapshot().csv_file_task_response_time)
        points = extract_points_from_df(df, 'Global Index', 'Response Time', 'Task ID', 'Task Try ID', 'Was Dispatched')
        x_domain = extract_x_range_from_points(points, x_index=0)
        y_domain = extract_y_range_from_points(points, y_index=1)

        # Get dispatch statistics from preloaded metadata
        metadata = get_run_snapshot().metadata
        dispatched_count = metadata.get('dispatched_tasks', 0)
        undispatched_count = metadata.get('undispatched_tasks', 0)

        return ({
            'points': downsample_points(points, y_index=1, target_point_count=current_app.config["DOWNSAMPLE_POINTS"]),
            'x_domain': x_domain,
            'y_domain': y_domain,
            'x_tick_values': compute_linear_tick_values(x_domain),
            'y_tick_values': compute_linear_tick_values(y_domain),
            'x_tick_formatter': d3_int_formatter(),
            'y_tick_formatter': d3_time_formatter(),
            'dispatched_count': dispatched_count,
            'undispatched_count': undispatched_count
        })

    except Exception as e:
        get_run_snapshot().log_error(f"Error in get_task_response_time: {e}")
        raise ChartBuildError(str(e)) from e
