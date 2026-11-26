from taskvine_report.vine_report.request_context import get_run_snapshot
from taskvine_report.utils import *
from flask import current_app
from taskvine_report.vine_report.chart_errors import ChartBuildError


@check_and_reload_data()
def get_task_concurrency(args):
    try:
        # check if recovery-task-only parameter is set
        recovery_only = args.get('recovery-task-only', 'false').lower() == 'true'
        
        # select appropriate CSV file based on parameter
        csv_file = (get_run_snapshot().csv_file_task_concurrency_recovery_only
                   if recovery_only 
                   else get_run_snapshot().csv_file_task_concurrency)
        
        df = read_csv_frame(csv_file)
        phase_data = {}
        for phase in ['Waiting', 'Committing', 'Executing', 'Retrieving', 'Done']:
            phase_points = extract_points_from_df(df, 'time', phase)
            phase_data[f"tasks_{phase.lower()}"] = downsample_points(phase_points, target_point_count=current_app.config["DOWNSAMPLE_POINTS"])

        x_domain = get_current_time_domain()
        y_domain = extract_y_range_from_series_points(phase_data)

        return ({
            **phase_data,
            'x_domain': x_domain,
            'y_domain': y_domain,
            'x_tick_values': compute_linear_tick_values(x_domain),
            'y_tick_values': compute_linear_tick_values(y_domain),
            'x_tick_formatter': d3_time_formatter(),
            'y_tick_formatter': d3_int_formatter(),
        })

    except Exception as e:
        get_run_snapshot().log_error(f"Error in get_task_concurrency: {e}")
        raise ChartBuildError(str(e)) from e
