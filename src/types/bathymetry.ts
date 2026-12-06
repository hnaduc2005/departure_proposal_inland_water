export interface BathymetryPoint {
  record_id: number;
  x: number;
  y: number;
  longitude: number;
  latitude: number;
  bed_elevation_m: number;
}

export interface BathymetryDataset {
  name: string;
  file_name: string;
  record_count: number;
  valid_point_count: number;
  rejected_record_count: number;
  shape_type: string;
  fields: Array<{ name: string; type: string; decimal_places: number }>;
  elevation_field: string;
  source_crs: string;
  source_crs_name: string;
  output_crs: string;
  vertical_datum: string;
  vertical_datum_source: string;
  survey_year: number;
  source_url: string;
  license: string;
  bounds_wgs84: [number, number, number, number];
  min_bed_elevation_m: number;
  max_bed_elevation_m: number;
  version: string;
  used_in_assessment: boolean;
}

export interface BathymetryStatus {
  available: boolean;
  issue: string | null;
  dataset: BathymetryDataset | null;
  sample: {
    matched_count: number;
    returned_count: number;
    sampled: boolean;
    points: BathymetryPoint[];
  } | null;
}

export interface NearestBedPoint {
  found: boolean;
  radius_m: number;
  distance_m: number;
  point: BathymetryPoint | null;
  vertical_datum: string;
  survey_year: number;
  interpolated: boolean;
  used_in_assessment: boolean;
}
