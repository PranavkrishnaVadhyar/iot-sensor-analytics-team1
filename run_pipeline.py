import argparse
import os
import sys

import matplotlib
matplotlib.use("Agg")

from src.ingestion.ingestion import TelemetryIngestor
from src.analyzer import IoTSensorAnalyzer
from src.visualization.visualizer import IoTTelemetryVisualizer

     
log_file_name = "iot_telemetry_audit.log"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--report-dir", default="reports")
    args = parser.parse_args()

    try:
        #ingestion
        print("=" * 60)
        print("Ingestion: reading and auditing the raw file")
        print("=" * 60)
        ingestor = TelemetryIngestor(args.input, args.output_dir, "air_quality_iot_clean.csv", log_name=log_file_name)
        ingestor.run()

        print(f"Raw records     : {ingestor.total}")
        print(f"Clean records   : {len(ingestor.valid_rows)}")
        print(f"Faulty records  : {len(ingestor.rejected)}")


        for reason, count in ingestor.reason_counts.items():
            print(f"    {reason}: {count}")

        
        print(f"Clean CSV       : {ingestor.clean_file}")
        print(f"Audit log       : {ingestor.log_file}")

        if len(ingestor.valid_rows) == 0:
            print("ERROR: no valid records left after ingestion")
            return 1

        
        if os.path.getsize(ingestor.clean_file) == 0 or os.path.getsize(ingestor.log_file) == 0:
            print("ERROR: an output file is empty")
            return 1


        print()
        print("=" * 60)
        
        print("Analysis: loading the clean file into IoTSensorAnalyzer")
        print("=" * 60)


        analyzer = IoTSensorAnalyzer()
        analyzer.load_data(ingestor.clean_file)

        print(analyzer.get_overview())
        print()

        print(analyzer.get_summary_stats())
        print()

        print(analyzer.compute_zscores().head())

                # Q4: min-max scaling and array properties
        scaled_co = analyzer.minmax_scale_channel("co")
        print("Scaled CO min/max:", scaled_co.min(), scaled_co.max())
        print(analyzer.describe_array("co"))


        anomaly_result = analyzer.isolate_multichannel_anomalies(threshold=3.0)
        print("All three channels:", anomaly_result["all_three_count"])
        print("At least two      :", anomaly_result["at_least_two_count"])
        print("Mask matches loop :", anomaly_result["all_three_match"], anomaly_result["at_least_two_match"])


        print(analyzer.fit_co_ols_model())


        co_pivot = analyzer.build_co_pivot_table(bins=[-10, 15, 25, 35, 60], labels=["Cold", "Moderate", "Warm", "Hot"])
        print(co_pivot.head())


        print(analyzer.rank_gas_spikes_long(top_n=10))
        
        print()
        print("=" * 60)
        print("Visualization")
        print("=" * 60)
        os.makedirs(args.report_dir, exist_ok=True)



        analysis_data = analyzer.get_analysis_data()
        visualizer = IoTTelemetryVisualizer(analysis_data, report_dir=args.report_dir)
        visualizer.plot_co_envelope()
        visualizer.plot_heatmap_and_violin()

        dashboard_path = os.path.join(args.report_dir, "interactive_dashboard.html")
        create_dashboard(analysis_data, output_file=dashboard_path)
        print(f"Dashboard       : {dashboard_path}")

    except (FileNotFoundError, ValueError) as error:
        print(f"ERROR: {error}")
        return 1

    print()
    print("Pipeline finished successfully")
    return 0


if __name__ == "__main__":
    sys.exit(main())