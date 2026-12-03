//! KAGUYA PACE pitch-angle kernels.
//!
//! Python owns the instrument conventions: it prepares calibrated detector
//! looks (count values, effective exposure, and the calibration look grid of
//! polar/azimuth angles, detector mask and solid-angle weights). These kernels
//! compute look pitch angles against the record's magnetic field and bin all
//! records of a batch into energy x pitch cells in one call.
//!
//! A batch shares one look grid ``(energy, look)``: records of one angular
//! shape and energy-sweep table see the same calibrated directions, so the
//! unit look vectors are computed once per batch instead of once per record.

use ndarray::{s, Array2, Array3, ArrayView2, ArrayView3};
use numpy::{
    IntoPyArray, PyArray2, PyArray3, PyReadonlyArray1, PyReadonlyArray2, PyReadonlyArray3,
};
use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use rayon::prelude::*;

/// Quantity binned into pitch cells: summed counts or a solid-angle weighted
/// mean of energy flux.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum PitchValue {
    Counts,
    EnergyFlux,
}

impl PitchValue {
    fn parse(value: &str) -> PyResult<Self> {
        match value {
            "counts" => Ok(Self::Counts),
            "energy_flux" => Ok(Self::EnergyFlux),
            _ => Err(PyValueError::new_err(
                "value must be 'counts' or 'energy_flux'",
            )),
        }
    }
}

/// Unit look vector of polar angle ``theta`` and azimuth ``phi`` in degrees.
fn look_unit(theta_deg: f64, phi_deg: f64) -> [f64; 3] {
    let theta = theta_deg.to_radians();
    let phi = phi_deg.to_radians();
    [
        phi.cos() * theta.cos(),
        phi.sin() * theta.cos(),
        theta.sin(),
    ]
}

/// The field and its norm, or ``None`` for a non-finite or zero vector.
fn field_norm(field: [f64; 3]) -> Option<f64> {
    let norm = (field[0] * field[0] + field[1] * field[1] + field[2] * field[2]).sqrt();
    (norm.is_finite() && norm != 0.0).then_some(norm)
}

/// Pitch angle in degrees between a unit look vector and the field.
fn pitch_deg(unit: [f64; 3], field: [f64; 3], norm: f64) -> f64 {
    let cosine =
        ((unit[0] * field[0] + unit[1] * field[1] + unit[2] * field[2]) / norm).clamp(-1.0, 1.0);
    cosine.acos().to_degrees()
}

/// Pitch cell of ``pitch`` for strictly increasing ``edges``. Cells are
/// half-open except the last one, which includes its upper edge.
fn pitch_cell(edges: &[f64], pitch: f64) -> Option<usize> {
    let cells = edges.len() - 1;
    if !(pitch >= edges[0] && pitch <= edges[cells]) {
        return None;
    }
    let upper = edges.partition_point(|&edge| edge <= pitch);
    Some((upper - 1).min(cells - 1))
}

fn validate_edges(edges: &[f64]) -> PyResult<()> {
    if edges.len() < 2 {
        return Err(PyValueError::new_err(
            "edges must contain at least two values",
        ));
    }
    if !edges.windows(2).all(|pair| pair[0] < pair[1]) {
        return Err(PyValueError::new_err("edges must be strictly increasing"));
    }
    Ok(())
}

/// Calibration look grid shared by every record of a batch.
#[derive(Debug, Clone)]
pub(crate) struct LookGrid {
    energies: usize,
    looks: usize,
    unit: Vec<[f64; 3]>,
    active: Vec<bool>,
    weights: Vec<f64>,
}

impl LookGrid {
    /// ``detector_bins == 1`` marks a calibrated look; any other value (the
    /// padding of a smaller angular shape included) is ignored.
    pub(crate) fn new(
        theta_deg: ArrayView2<'_, f64>,
        phi_deg: ArrayView2<'_, f64>,
        detector_bins: ArrayView2<'_, i64>,
        weights: ArrayView2<'_, f64>,
    ) -> Result<Self, String> {
        let shape = theta_deg.shape();
        if phi_deg.shape() != shape || detector_bins.shape() != shape || weights.shape() != shape {
            return Err(
                "theta_deg, phi_deg, detector_bins, and weights must share one (energy, look) shape"
                    .to_string(),
            );
        }
        let unit = theta_deg
            .iter()
            .zip(phi_deg.iter())
            .map(|(&theta, &phi)| look_unit(theta, phi))
            .collect();
        Ok(Self {
            energies: shape[0],
            looks: shape[1],
            unit,
            active: detector_bins.iter().map(|&bin| bin == 1).collect(),
            weights: weights.iter().copied().collect(),
        })
    }
}

#[derive(Clone, Copy, Debug, Default)]
struct CellSums {
    hits: usize,
    finite: usize,
    sum: f64,
    numerator: f64,
    denominator: f64,
    exposed: usize,
    exposure: f64,
}

/// Energy x pitch outputs of a batch, each flat ``(records, energies, cells)``.
#[derive(Debug)]
pub(crate) struct PitchSpectra {
    pub(crate) spectrum: Vec<f64>,
    pub(crate) exposure: Vec<f64>,
    pub(crate) detector_samples: Vec<f64>,
}

/// Bin every record of a batch into energy x pitch cells.
///
/// Per cell, ``spectrum`` is the sum of finite counts (or the weighted mean of
/// finite energy flux with finite weights) when at least ``min_look_bins``
/// calibrated looks fall in the cell and at least that many are finite;
/// ``exposure`` sums the positive finite exposures of looks with finite values
/// and ``detector_samples`` counts them, both when that count reaches
/// ``min_look_bins``. Cells without enough looks stay NaN, and so does every
/// cell of a record whose field is non-finite or zero.
pub(crate) fn bin_pitch_spectra(
    values: ArrayView3<'_, f64>,
    exposure: ArrayView3<'_, f64>,
    magnetic_field: ArrayView2<'_, f64>,
    grid: &LookGrid,
    edges: &[f64],
    value: PitchValue,
    min_look_bins: usize,
) -> PitchSpectra {
    let records = values.shape()[0];
    let cells = edges.len() - 1;
    let stride = grid.energies * cells;
    let mut spectrum = vec![f64::NAN; records * stride];
    let mut exposure_out = vec![f64::NAN; records * stride];
    let mut detector_samples = vec![f64::NAN; records * stride];
    if stride == 0 {
        return PitchSpectra {
            spectrum,
            exposure: exposure_out,
            detector_samples,
        };
    }
    spectrum
        .par_chunks_mut(stride)
        .zip(exposure_out.par_chunks_mut(stride))
        .zip(detector_samples.par_chunks_mut(stride))
        .enumerate()
        .for_each(|(record, ((spectrum_row, exposure_row), samples_row))| {
            let field = [
                magnetic_field[[record, 0]],
                magnetic_field[[record, 1]],
                magnetic_field[[record, 2]],
            ];
            let Some(norm) = field_norm(field) else {
                return;
            };
            let mut sums = vec![CellSums::default(); cells];
            for energy in 0..grid.energies {
                sums.fill(CellSums::default());
                let record_values = values.slice(s![record, energy, ..]);
                let record_exposure = exposure.slice(s![record, energy, ..]);
                let offset = energy * grid.looks;
                for (look, (&sample, &look_exposure)) in
                    record_values.iter().zip(record_exposure.iter()).enumerate()
                {
                    let index = offset + look;
                    if !grid.active[index] {
                        continue;
                    }
                    let Some(cell) = pitch_cell(edges, pitch_deg(grid.unit[index], field, norm))
                    else {
                        continue;
                    };
                    let cell_sums = &mut sums[cell];
                    cell_sums.hits += 1;
                    match value {
                        PitchValue::Counts => {
                            if sample.is_finite() {
                                cell_sums.finite += 1;
                                cell_sums.sum += sample;
                            }
                        }
                        PitchValue::EnergyFlux => {
                            let weight = grid.weights[index];
                            if sample.is_finite() && weight.is_finite() {
                                cell_sums.finite += 1;
                                cell_sums.numerator += sample * weight;
                                cell_sums.denominator += weight;
                            }
                        }
                    }
                    if sample.is_finite() && look_exposure.is_finite() && look_exposure > 0.0 {
                        cell_sums.exposed += 1;
                        cell_sums.exposure += look_exposure;
                    }
                }
                for (cell, cell_sums) in sums.iter().enumerate() {
                    let out = energy * cells + cell;
                    if cell_sums.hits >= min_look_bins && cell_sums.finite >= min_look_bins {
                        match value {
                            PitchValue::Counts => spectrum_row[out] = cell_sums.sum,
                            PitchValue::EnergyFlux => {
                                if cell_sums.denominator != 0.0 {
                                    spectrum_row[out] = cell_sums.numerator / cell_sums.denominator;
                                }
                            }
                        }
                    }
                    if cell_sums.exposed >= min_look_bins {
                        exposure_row[out] = cell_sums.exposure;
                        samples_row[out] = cell_sums.exposed as f64;
                    }
                }
            }
        });
    PitchSpectra {
        spectrum,
        exposure: exposure_out,
        detector_samples,
    }
}

/// Look pitch angles of every record of a batch, flat ``(records, energies, looks)``.
/// Records whose field is non-finite or zero get NaN.
pub(crate) fn batch_pitch_angles(magnetic_field: ArrayView2<'_, f64>, grid: &LookGrid) -> Vec<f64> {
    let records = magnetic_field.shape()[0];
    let stride = grid.energies * grid.looks;
    let mut out = vec![f64::NAN; records * stride];
    if stride == 0 {
        return out;
    }
    out.par_chunks_mut(stride)
        .enumerate()
        .for_each(|(record, row)| {
            let field = [
                magnetic_field[[record, 0]],
                magnetic_field[[record, 1]],
                magnetic_field[[record, 2]],
            ];
            if let Some(norm) = field_norm(field) {
                for (pitch, &unit) in row.iter_mut().zip(grid.unit.iter()) {
                    *pitch = pitch_deg(unit, field, norm);
                }
            }
        });
    out
}

/// ``(spectrum, exposure, detector_samples)`` returned to Python.
type SpectraArrays<'py> = (
    Bound<'py, PyArray3<f64>>,
    Bound<'py, PyArray3<f64>>,
    Bound<'py, PyArray3<f64>>,
);

/// Bin a batch of PACE records that share one calibration look grid.
///
/// ``values`` and ``exposure`` are ``(records, energy, look)``; ``theta_deg``,
/// ``phi_deg``, ``detector_bins`` and ``weights`` are the shared ``(energy,
/// look)`` grid; ``magnetic_field`` is ``(records, 3)`` in the look frame.
/// Returns ``(spectrum, exposure, detector_samples)``, each ``(records,
/// energy, pitch cell)``. The GIL is released while binning.
#[pyfunction]
#[allow(clippy::too_many_arguments)]
pub(crate) fn pitch_angle_spectra_batch<'py>(
    py: Python<'py>,
    values: PyReadonlyArray3<'py, f64>,
    exposure: PyReadonlyArray3<'py, f64>,
    magnetic_field: PyReadonlyArray2<'py, f64>,
    theta_deg: PyReadonlyArray2<'py, f64>,
    phi_deg: PyReadonlyArray2<'py, f64>,
    detector_bins: PyReadonlyArray2<'py, i64>,
    weights: PyReadonlyArray2<'py, f64>,
    edges: PyReadonlyArray1<'py, f64>,
    value: &str,
    min_look_bins: usize,
) -> PyResult<SpectraArrays<'py>> {
    let value = PitchValue::parse(value)?;
    let values = values.as_array();
    let exposure = exposure.as_array();
    let grid = LookGrid::new(
        theta_deg.as_array(),
        phi_deg.as_array(),
        detector_bins.as_array(),
        weights.as_array(),
    )
    .map_err(PyValueError::new_err)?;
    let records = values.shape()[0];
    if values.shape() != [records, grid.energies, grid.looks] || exposure.shape() != values.shape()
    {
        return Err(PyValueError::new_err(
            "values and exposure must have shape (records, energy, look) of the look grid",
        ));
    }
    let magnetic = magnetic_field.as_array();
    if magnetic.shape() != [records, 3] {
        return Err(PyValueError::new_err(
            "magnetic_field must have shape (records, 3)",
        ));
    }
    let edges = edges.as_array().to_vec();
    validate_edges(&edges)?;
    let result = py.detach(|| {
        bin_pitch_spectra(
            values,
            exposure,
            magnetic,
            &grid,
            &edges,
            value,
            min_look_bins,
        )
    });
    let shape = (records, grid.energies, edges.len() - 1);
    let array = |data: Vec<f64>| {
        Array3::from_shape_vec(shape, data)
            .map(|array| array.into_pyarray(py))
            .map_err(|error| PyRuntimeError::new_err(error.to_string()))
    };
    Ok((
        array(result.spectrum)?,
        array(result.exposure)?,
        array(result.detector_samples)?,
    ))
}

/// Look pitch angles ``(records, energy, look)`` of records that share one
/// ``(energy, look)`` look grid; ``magnetic_field`` is ``(records, 3)``.
/// Records whose field is non-finite or zero get NaN.
#[pyfunction]
pub(crate) fn pitch_angles_deg_batch<'py>(
    py: Python<'py>,
    theta_deg: PyReadonlyArray2<'py, f64>,
    phi_deg: PyReadonlyArray2<'py, f64>,
    magnetic_field: PyReadonlyArray2<'py, f64>,
) -> PyResult<Bound<'py, PyArray3<f64>>> {
    let theta = theta_deg.as_array();
    let phi = phi_deg.as_array();
    if theta.shape() != phi.shape() {
        return Err(PyValueError::new_err(
            "theta_deg and phi_deg must have the same shape",
        ));
    }
    let magnetic = magnetic_field.as_array();
    if magnetic.ncols() != 3 {
        return Err(PyValueError::new_err(
            "magnetic_field must have shape (records, 3)",
        ));
    }
    let records = magnetic.nrows();
    let detector = Array2::<i64>::ones(theta.raw_dim());
    let weights = Array2::<f64>::zeros(theta.raw_dim());
    let grid = LookGrid::new(theta, phi, detector.view(), weights.view())
        .map_err(PyValueError::new_err)?;
    let out = py.detach(|| batch_pitch_angles(magnetic, &grid));
    Array3::from_shape_vec((records, grid.energies, grid.looks), out)
        .map(|array| array.into_pyarray(py))
        .map_err(|error| PyRuntimeError::new_err(error.to_string()))
}

/// Look pitch angles of one record; raises for a non-finite or zero field.
#[pyfunction]
pub(crate) fn pitch_angles_deg<'py>(
    py: Python<'py>,
    theta_deg: PyReadonlyArray2<'py, f64>,
    phi_deg: PyReadonlyArray2<'py, f64>,
    magnetic_field: PyReadonlyArray1<'py, f64>,
) -> PyResult<Bound<'py, PyArray2<f64>>> {
    let theta = theta_deg.as_array();
    let phi = phi_deg.as_array();
    let magnetic = magnetic_field.as_array();
    if theta.shape() != phi.shape() {
        return Err(PyValueError::new_err(
            "theta_deg and phi_deg must have the same shape",
        ));
    }
    if magnetic.len() != 3 {
        return Err(PyValueError::new_err("magnetic_field must have length 3"));
    }
    let field = [magnetic[0], magnetic[1], magnetic[2]];
    let Some(norm) = field_norm(field) else {
        return Err(PyValueError::new_err(
            "magnetic_field must be a finite non-zero vector",
        ));
    };
    let out = theta
        .iter()
        .zip(phi.iter())
        .map(|(&theta, &phi)| pitch_deg(look_unit(theta, phi), field, norm))
        .collect();
    let array = Array2::from_shape_vec(theta.raw_dim(), out)
        .map_err(|error| PyRuntimeError::new_err(error.to_string()))?;
    Ok(array.into_pyarray(py))
}

/// Energy x pitch binning of one record with precomputed look pitch angles.
#[pyfunction]
#[allow(clippy::too_many_arguments)]
pub(crate) fn bin_energy_pitch<'py>(
    py: Python<'py>,
    values: PyReadonlyArray2<'py, f64>,
    pitch_deg: PyReadonlyArray2<'py, f64>,
    detector_bins: PyReadonlyArray2<'py, i64>,
    weights: PyReadonlyArray2<'py, f64>,
    edges: PyReadonlyArray1<'py, f64>,
    value: &str,
    min_look_bins: usize,
) -> PyResult<Bound<'py, PyArray2<f64>>> {
    let values = values.as_array();
    let pitch_deg = pitch_deg.as_array();
    let detector_bins = detector_bins.as_array();
    let weights = weights.as_array();
    let edges = edges.as_array();
    if values.shape() != pitch_deg.shape()
        || values.shape() != detector_bins.shape()
        || values.shape() != weights.shape()
    {
        return Err(PyValueError::new_err(
            "values, pitch_deg, detector_bins, and weights must have the same shape",
        ));
    }
    if edges.len() < 2 {
        return Err(PyValueError::new_err(
            "edges must contain at least two values",
        ));
    }
    let value = PitchValue::parse(value)?;

    let energy_count = values.shape()[0];
    let look_count = values.shape()[1];
    let bin_count = edges.len() - 1;
    let mut out = vec![f64::NAN; energy_count * bin_count];

    for energy_index in 0..energy_count {
        for bin_index in 0..bin_count {
            let lower = edges[bin_index];
            let upper = edges[bin_index + 1];
            let is_last = bin_index == bin_count - 1;
            let mut hits = 0_usize;
            let mut finite_hits = 0_usize;
            let mut summed = 0.0_f64;
            let mut numerator = 0.0_f64;
            let mut denominator = 0.0_f64;

            for look_index in 0..look_count {
                if detector_bins[[energy_index, look_index]] != 1 {
                    continue;
                }
                let pitch = pitch_deg[[energy_index, look_index]];
                let in_pitch = if is_last {
                    pitch >= lower && pitch <= upper
                } else {
                    pitch >= lower && pitch < upper
                };
                if !in_pitch {
                    continue;
                }
                hits += 1;
                let sample = values[[energy_index, look_index]];
                match value {
                    PitchValue::Counts => {
                        if sample.is_finite() {
                            finite_hits += 1;
                            summed += sample;
                        }
                    }
                    PitchValue::EnergyFlux => {
                        let weight = weights[[energy_index, look_index]];
                        if sample.is_finite() && weight.is_finite() {
                            finite_hits += 1;
                            numerator += sample * weight;
                            denominator += weight;
                        }
                    }
                }
            }

            if hits < min_look_bins || finite_hits < min_look_bins {
                continue;
            }
            let output_index = energy_index * bin_count + bin_index;
            match value {
                PitchValue::Counts => out[output_index] = summed,
                PitchValue::EnergyFlux => {
                    if denominator != 0.0 {
                        out[output_index] = numerator / denominator;
                    }
                }
            }
        }
    }

    let array = Array2::from_shape_vec((energy_count, bin_count), out)
        .map_err(|error| PyRuntimeError::new_err(error.to_string()))?;
    Ok(array.into_pyarray(py))
}

#[cfg(test)]
mod tests {
    use super::*;
    use ndarray::{arr2, Array3};

    const EDGES: [f64; 4] = [0.0, 60.0, 120.0, 180.0];

    /// One energy row with looks along +x, +y, -x, +z (phi, theta in degrees).
    fn grid(detector: [i64; 4]) -> LookGrid {
        let theta = arr2(&[[0.0, 0.0, 0.0, 90.0]]);
        let phi = arr2(&[[0.0, 90.0, 180.0, 0.0]]);
        let detector = arr2(&[detector]);
        let weights = arr2(&[[1.0, 2.0, 3.0, 4.0]]);
        LookGrid::new(theta.view(), phi.view(), detector.view(), weights.view()).unwrap()
    }

    fn batch(values: [f64; 4], exposure: [f64; 4]) -> (Array3<f64>, Array3<f64>) {
        (
            Array3::from_shape_vec((1, 1, 4), values.to_vec()).unwrap(),
            Array3::from_shape_vec((1, 1, 4), exposure.to_vec()).unwrap(),
        )
    }

    fn assert_cells(actual: &[f64], expected: &[f64]) {
        assert_eq!(actual.len(), expected.len());
        for (a, e) in actual.iter().zip(expected) {
            assert!(
                (a.is_nan() && e.is_nan()) || (a - e).abs() <= 1e-12 * e.abs().max(1.0),
                "{actual:?} != {expected:?}"
            );
        }
    }

    #[test]
    fn pitch_cell_is_half_open_except_the_last_cell() {
        assert_eq!(pitch_cell(&EDGES, 0.0), Some(0));
        assert_eq!(pitch_cell(&EDGES, 59.999), Some(0));
        assert_eq!(pitch_cell(&EDGES, 60.0), Some(1));
        assert_eq!(pitch_cell(&EDGES, 180.0), Some(2));
        assert_eq!(pitch_cell(&EDGES, 180.5), None);
        assert_eq!(pitch_cell(&EDGES, -0.5), None);
        assert_eq!(pitch_cell(&EDGES, f64::NAN), None);
    }

    #[test]
    fn batch_pitch_matches_the_single_record_formula() {
        let grid = grid([1, 1, 1, 1]);
        let field = arr2(&[[1.0, 2.0, -0.5], [0.0, 0.0, 3.0]]);
        let pitch = batch_pitch_angles(field.view(), &grid);
        for record in 0..2 {
            let b = [field[[record, 0]], field[[record, 1]], field[[record, 2]]];
            let norm = field_norm(b).unwrap();
            for look in 0..4 {
                let expected = pitch_deg(grid.unit[look], b, norm);
                assert_eq!(pitch[record * 4 + look].to_bits(), expected.to_bits());
            }
        }
    }

    #[test]
    fn counts_sum_per_pitch_cell_and_ignore_padding() {
        // B along +x: pitch 0 (+x), 90 (+y), 180 (-x), 90 (+z). The +z look is
        // padding (detector 0) and must not contribute.
        let grid = grid([1, 1, 1, 0]);
        let (values, exposure) = batch([2.0, 5.0, 7.0, 100.0], [0.5, 0.25, 1.0, 9.0]);
        let field = arr2(&[[3.0, 0.0, 0.0]]);
        let result = bin_pitch_spectra(
            values.view(),
            exposure.view(),
            field.view(),
            &grid,
            &EDGES,
            PitchValue::Counts,
            1,
        );
        assert_cells(&result.spectrum, &[2.0, 5.0, 7.0]);
        assert_cells(&result.exposure, &[0.5, 0.25, 1.0]);
        assert_cells(&result.detector_samples, &[1.0, 1.0, 1.0]);
    }

    #[test]
    fn non_finite_values_and_exposure_are_excluded_separately() {
        let grid = grid([1, 1, 1, 1]);
        // The +y look (90) has NaN counts; the +z look (90) has zero exposure.
        let (values, exposure) = batch([2.0, f64::NAN, 7.0, 4.0], [0.5, 0.25, f64::NAN, 0.0]);
        let field = arr2(&[[1.0, 0.0, 0.0]]);
        let result = bin_pitch_spectra(
            values.view(),
            exposure.view(),
            field.view(),
            &grid,
            &EDGES,
            PitchValue::Counts,
            1,
        );
        assert_cells(&result.spectrum, &[2.0, 4.0, 7.0]);
        assert_cells(&result.exposure, &[0.5, f64::NAN, f64::NAN]);
        assert_cells(&result.detector_samples, &[1.0, f64::NAN, f64::NAN]);
    }

    #[test]
    fn min_look_bins_requires_enough_hits_and_finite_hits() {
        let grid = grid([1, 1, 1, 1]);
        let (values, exposure) = batch([2.0, 5.0, 7.0, 4.0], [1.0, 1.0, 1.0, 1.0]);
        let field = arr2(&[[1.0, 0.0, 0.0]]);
        let result = bin_pitch_spectra(
            values.view(),
            exposure.view(),
            field.view(),
            &grid,
            &EDGES,
            PitchValue::Counts,
            2,
        );
        assert_cells(&result.spectrum, &[f64::NAN, 9.0, f64::NAN]);
        assert_cells(&result.exposure, &[f64::NAN, 2.0, f64::NAN]);
        assert_cells(&result.detector_samples, &[f64::NAN, 2.0, f64::NAN]);

        let (values, exposure) = batch([2.0, f64::NAN, 7.0, 4.0], [1.0, 1.0, 1.0, 1.0]);
        let result = bin_pitch_spectra(
            values.view(),
            exposure.view(),
            field.view(),
            &grid,
            &EDGES,
            PitchValue::Counts,
            2,
        );
        assert_cells(&result.spectrum, &[f64::NAN, f64::NAN, f64::NAN]);
    }

    #[test]
    fn energy_flux_is_the_weighted_mean_of_finite_looks() {
        let grid = grid([1, 1, 1, 1]);
        let (values, exposure) = batch([2.0, 5.0, 7.0, 8.0], [1.0, 1.0, 1.0, 1.0]);
        let field = arr2(&[[1.0, 0.0, 0.0]]);
        let result = bin_pitch_spectra(
            values.view(),
            exposure.view(),
            field.view(),
            &grid,
            &EDGES,
            PitchValue::EnergyFlux,
            1,
        );
        // Middle cell: looks +y (weight 2) and +z (weight 4).
        assert_cells(&result.spectrum, &[2.0, (5.0 * 2.0 + 8.0 * 4.0) / 6.0, 7.0]);
    }

    #[test]
    fn records_without_a_usable_field_stay_nan() {
        let grid = grid([1, 1, 1, 1]);
        let values = Array3::from_elem((3, 1, 4), 1.0);
        let exposure = Array3::from_elem((3, 1, 4), 1.0);
        let field = arr2(&[[0.0, 0.0, 0.0], [f64::NAN, 1.0, 0.0], [0.0, 0.0, 2.0]]);
        let result = bin_pitch_spectra(
            values.view(),
            exposure.view(),
            field.view(),
            &grid,
            &EDGES,
            PitchValue::Counts,
            1,
        );
        assert!(result.spectrum[..6].iter().all(|value| value.is_nan()));
        assert!(result.detector_samples[..6]
            .iter()
            .all(|value| value.is_nan()));
        // B along +z: +x, +y, -x are perpendicular (90) and +z is parallel (0).
        assert_cells(&result.spectrum[6..], &[1.0, 3.0, f64::NAN]);
        let pitch = batch_pitch_angles(field.view(), &grid);
        assert!(pitch[..8].iter().all(|value| value.is_nan()));
    }
}
