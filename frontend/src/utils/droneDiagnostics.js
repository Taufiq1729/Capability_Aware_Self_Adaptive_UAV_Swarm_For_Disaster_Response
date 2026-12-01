const CAPABILITY_LABELS = [
  { key: 'c_RGB', label: 'RGB Camera' },
  { key: 'c_Thermal', label: 'Thermal FLIR' },
  { key: 'c_LiDAR', label: 'LiDAR' },
  { key: 'c_Communication', label: 'Comm Radio' },
  { key: 'c_Mobility', label: 'Motor / Mobility' },
  { key: 'c_Localization', label: 'GPS / Loc' },
  { key: 'c_Energy', label: 'Battery' },
  { key: 'c_Compute', label: 'Compute' }
];

/**
 * Returns a list of degraded subsystems for a UAV based on its capability vector and diagnosis.
 */
export function getDegradedSubsystems(drone, detailedState = null, threshold = 0.55) {
  const cap = detailedState?.capabilities || drone?.capabilities || {};
  const issues = [];
  CAPABILITY_LABELS.forEach(({ key, label }) => {
    const val = cap[key];
    if (typeof val === 'number' && val < threshold) {
      issues.push({ key, label, value: val });
    }
  });

  const primary = detailedState?.diagnosis?.primary_fault;
  if (issues.length === 0 && primary && primary.component && primary.component !== 'none') {
    issues.push({
      key: primary.component,
      label: primary.component.replace(/_/g, ' '),
      value: null
    });
  }

  return issues;
}

export function formatDegradedSummary(drone, detailedState = null) {
  const issues = getDegradedSubsystems(drone, detailedState);
  if (issues.length === 0) return null;
  return issues
    .map((item) => (item.value !== null ? `${item.label} (${item.value.toFixed(2)})` : item.label))
    .join(', ');
}
