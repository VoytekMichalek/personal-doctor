(() => {
  const trends = document.querySelector('[data-activity-series]');
  if (!trends) return;

  const points = JSON.parse(trends.dataset.activitySeries);
  const grouping = trends.dataset.grouping;
  const regularNumber = new Intl.NumberFormat('en-AU', {maximumFractionDigits: 2});
  const axisNumber = new Intl.NumberFormat('en-AU', {notation: 'compact', maximumFractionDigits: 2});
  const zoneColors = [1, 2, 3, 4, 5].map(zone => `activity-zone-${zone}`);
  const configs = {
    distance: {
      title: 'Distance', values: point => [point.distance], colors: ['activity-distance-bar'],
      empty: 'No distance recorded in this date range.',
    },
    duration: {
      title: 'Training time', values: point => [point.duration], colors: ['activity-time-bar'],
      empty: 'No training time recorded in this date range.',
    },
    zones: {
      title: 'Time in heart-rate zones', values: point => point.zones, colors: zoneColors,
      empty: 'No zone time recorded in this date range.',
    },
  };
  const sum = values => values.reduce((total, value) => total + value, 0);

  function formatTime(seconds) {
    if (seconds > 0 && seconds < 60) return `${Math.round(seconds)}s`;
    const minutes = Math.round(seconds / 60);
    const hours = Math.floor(minutes / 60);
    return hours ? `${regularNumber.format(hours)}h ${String(minutes % 60).padStart(2, '0')}m` : `${minutes}m`;
  }

  function axisScale(peak) {
    const target = peak / 3;
    const magnitude = 10 ** Math.floor(Math.log10(target));
    const step = [1, 2, 2.5, 5, 10].find(value => value * magnitude >= target) * magnitude;
    const count = Math.ceil(peak / step);
    return Array.from({length: count + 1}, (_, index) => index * step);
  }

  function plot(chart) {
    const metric = chart.dataset.activityChart;
    const config = configs[metric];
    const values = points.map(config.values);
    const peak = Math.max(...values.map(sum));
    if (!peak) {
      const empty = document.createElement('p');
      empty.className = 'activity-chart-alternative';
      empty.textContent = config.empty;
      chart.replaceChildren(empty);
      return;
    }

    const width = chart.clientWidth;
    if (width < 100) return;
    const height = chart.clientHeight;
    const isDistance = metric === 'distance';
    const isZones = metric === 'zones';
    const timeUnit = peak >= 3600 ? 3600 : 60;
    const divisor = isDistance ? 1 : timeUnit;
    const unit = isDistance ? '' : timeUnit === 3600 ? 'h' : 'm';
    const ticks = axisScale(peak / divisor);
    const ceiling = ticks.at(-1);
    const left = isDistance ? 43 : 49;
    const right = 12;
    const top = 13;
    const baseline = height - 31;
    const plotWidth = width - left - right;
    const plotHeight = baseline - top;
    const column = plotWidth / points.length;
    const barWidth = Math.min(44, column * 0.68);
    const center = index => left + (index + 0.5) * column;
    const barHeight = value => plotHeight * value / divisor / ceiling;

    const svg = svgNode('svg', {
      viewBox: `0 0 ${width} ${height}`, role: 'group',
      'aria-label': `${config.title} by ${grouping}. Select a bar to see the activities in that period.`,
    });
    for (const tick of ticks) {
      const y = baseline - plotHeight * tick / ceiling;
      svg.append(svgNode('line', {x1: left, x2: width - right, y1: y, y2: y, class: 'activity-gridline'}));
      const text = svgNode('text', {x: left - 7, y: y + 4, 'text-anchor': 'end', class: 'activity-axis-label'});
      text.textContent = `${axisNumber.format(tick)}${unit}`;
      svg.append(text);
    }

    const tooltip = document.createElement('div');
    tooltip.className = 'activity-chart-tooltip';
    tooltip.hidden = true;
    tooltip.setAttribute('aria-hidden', 'true');
    const tooltipTitle = document.createElement('strong');
    const tooltipValue = document.createElement('span');
    tooltip.append(tooltipTitle, tooltipValue);

    const maxLabels = Math.min(points.length, Math.max(2, Math.floor(plotWidth / 66)));
    const labelled = new Set(Array.from({length: maxLabels}, (_, index) =>
      maxLabels === 1 ? 0 : Math.round(index * (points.length - 1) / (maxLabels - 1))));
    const links = [];
    function hideTooltip() {
      tooltip.hidden = true;
    }

    points.forEach((point, index) => {
      const x = center(index);
      if (labelled.has(index)) {
        const text = svgNode('text', {
          x: Math.max(left + 12, Math.min(width - 29, x)), y: height - 6,
          'text-anchor': 'middle', class: 'activity-axis-label',
        });
        text.textContent = point.label;
        svg.append(text);
      }

      const total = sum(values[index]);
      if (!point.count) return;
      const displayValue = isDistance ? `${regularNumber.format(total)} km` : formatTime(total);
      const activityCount = isZones ? point.with_zones : point.count;
      const measureDetail = isZones && !point.with_zones ? 'No recorded zone time' : displayValue;
      const activityDetail = `${activityCount} ${activityCount === 1 ? 'activity' : 'activities'}${isZones ? ' with zone data' : ''}`;
      const label = `${point.range}. ${measureDetail}. ${activityDetail}.`;

      const link = svgNode('a', {
        href: point.url, tabindex: links.length ? -1 : 0, 'aria-label': label, class: 'activity-chart-link',
      });
      links.push(link);
      link.append(svgNode('rect', {
        x: x - column / 2, y: top, width: column, height: plotHeight, rx: 3, class: 'activity-chart-hit',
      }));
      let bottom = baseline;
      values[index].forEach((value, part) => {
        if (!value) return;
        const height = barHeight(value);
        bottom -= height;
        link.append(svgNode('rect', {
          x: x - barWidth / 2, y: bottom, width: barWidth, height,
          rx: isZones ? 0 : Math.min(4, height / 3), class: `activity-bar ${config.colors[part]}`,
        }));
      });
      function showTooltip() {
        tooltipTitle.textContent = point.range;
        const zoneDetail = isZones && total ? values[index].map((seconds, part) =>
          `Z${part + 1} ${formatTime(seconds)}`).join(' · ') : activityDetail;
        tooltipValue.textContent = `${measureDetail} · ${zoneDetail}`;
        tooltip.hidden = false;
        const halfWidth = tooltip.offsetWidth / 2;
        tooltip.style.left = `${Math.max(halfWidth, Math.min(width - halfWidth, x))}px`;
      }
      link.addEventListener('mouseenter', showTooltip);
      link.addEventListener('mouseleave', hideTooltip);
      link.addEventListener('focus', showTooltip);
      link.addEventListener('blur', hideTooltip);
      svg.append(link);
    });

    svg.addEventListener('keydown', event => {
      const direction = event.key === 'ArrowLeft' ? -1 : event.key === 'ArrowRight' ? 1 : 0;
      const current = links.indexOf(event.target);
      if (!direction || current < 0) return;
      event.preventDefault();
      const next = links[current + direction];
      if (next) {
        links[current].setAttribute('tabindex', '-1');
        next.setAttribute('tabindex', '0');
        next.focus();
      }
    });
    chart.replaceChildren(svg, tooltip);
  }

  const charts = trends.querySelectorAll('[data-activity-chart]');
  charts.forEach(plot);
  const observer = new ResizeObserver(entries => entries.forEach(entry => plot(entry.target)));
  charts.forEach(chart => observer.observe(chart));
})();
