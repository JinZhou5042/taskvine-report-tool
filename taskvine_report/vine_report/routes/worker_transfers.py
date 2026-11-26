from taskvine_report.vine_report.request_context import get_run_snapshot
from taskvine_report.utils import *
from flask import current_app
from taskvine_report.vine_report.chart_errors import ChartBuildError


def _get_worker_transfer_data(role):
    try:
        csv_attr = "csv_file_worker_incoming_transfers" if role == "incoming" else "csv_file_worker_outgoing_transfers"
        df = read_csv_frame(get_run_snapshot().__getattribute__(csv_attr))

        data = extract_series_points_dict(df, 'time')

        x_domain = get_current_time_domain()
        y_domain = extract_y_range_from_series_points(data)

        return ({
            'transfers': downsample_series_points(data),
            'x_domain': x_domain,
            'y_domain': y_domain,
            'x_tick_values': compute_linear_tick_values(x_domain),
            'y_tick_values': compute_linear_tick_values(y_domain),
            'x_tick_formatter': d3_time_formatter(),
            'y_tick_formatter': d3_int_formatter(),
        })
    except Exception as e:
        get_run_snapshot().log_error(f"Error in get_worker_{role}_transfers: {e}")
        raise ChartBuildError(str(e)) from e


@check_and_reload_data()
def get_worker_incoming_transfers(args):
    return _get_worker_transfer_data("incoming")


@check_and_reload_data()
def get_worker_outgoing_transfers(args):
    return _get_worker_transfer_data("outgoing")
