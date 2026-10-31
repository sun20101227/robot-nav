// Leaflet adapter for the occupancy grid. Leaflet owns pan/zoom/controls and all
// vector rendering; this file only translates robot state into map layers.
import * as L from '/vendor/leaflet.esm.js';
import { gridDataUrl, mapBounds, cssColor } from '/common.js';

export function createRobotMap(elementId, { onClick } = {}) {
  const view = L.map(elementId, {
    crs: L.CRS.Simple,
    minZoom: -2,
    maxZoom: 8,
    zoomSnap: 0,
    zoomDelta: 0.5,
    attributionControl: false,
    zoomControl: true,
  });
  if (onClick) view.on('click', onClick);
  L.control.scale({ position: 'bottomleft', metric: true, imperial: false, maxWidth: 130 }).addTo(view);
  view.setView([0, 0], 0);

  // Until the operator pans/zooms, keep the site fitted when the layout changes.
  let userMoved = false;
  const container = view.getContainer();
  container.addEventListener('pointerdown', () => { userMoved = true; }, { passive: true });
  container.addEventListener('wheel', () => { userMoved = true; }, { passive: true });

  let occupancyLayer = null;
  let imageKey = '';
  let boundsValue = null;
  let robotMarker = null;
  let robotEl = null;
  let envelope = null;
  let pathLine = null;
  let targetMarker = null;
  let pendingMarker = null;

  function update(mapData, nav, goal) {
    const hasGrid = Boolean(mapData && mapData.cells && mapData.width && mapData.height && Array.isArray(mapData.origin));
    view.getContainer().classList.toggle('map-empty', !hasGrid);
    if (mapData) {
      const bounds = mapBounds(mapData);
      const url = gridDataUrl(mapData);
      const key = `${mapData.revision}:${document.documentElement.dataset.bsTheme}`;
      if (bounds && url) {
        if (!occupancyLayer) {
          occupancyLayer = L.imageOverlay(url, bounds, { className: 'occupancy-layer', interactive: false }).addTo(view);
          imageKey = key;
          boundsValue = bounds;
          view.fitBounds(bounds, { padding: [12, 12] });
        } else if (key !== imageKey) {
          occupancyLayer.setUrl(url);
          occupancyLayer.setBounds(bounds);
          imageKey = key;
          if (!boundsValue || boundsValue[0][0] !== bounds[0][0] || boundsValue[1][0] !== bounds[1][0]) {
            boundsValue = bounds;
            view.fitBounds(bounds, { padding: [12, 12] });
          }
        }
      }
    }

    if (nav?.pose) {
      const { x, y, yaw } = nav.pose;
      if (!robotMarker) {
        robotMarker = L.marker([y, x], {
          icon: L.divIcon({ className: 'robot-icon', html: '<span class="robot-body"></span>', iconSize: [0, 0], iconAnchor: [0, 0] }),
          interactive: false,
          keyboard: false,
          zIndexOffset: 1000,
        }).addTo(view);
        robotEl = robotMarker.getElement()?.querySelector('.robot-body') || null;
      } else {
        robotMarker.setLatLng([y, x]);
      }
      if (!robotEl) robotEl = robotMarker.getElement()?.querySelector('.robot-body') || null;
      if (robotEl) robotEl.style.transform = `rotate(${-yaw}rad)`;

      const radius = mapData?.robot?.envelopeRadiusM ?? 0.35;
      const brand = cssColor('--brand', '#0b6e7f');
      if (!envelope) {
        envelope = L.circle([y, x], {
          radius, color: brand, weight: 1.5, opacity: .55,
          fill: false, dashArray: '5 5', interactive: false,
        }).addTo(view);
      } else {
        envelope.setLatLng([y, x]);
        envelope.setRadius(radius);
        envelope.setStyle({ color: brand });
      }
    } else {
      if (robotMarker) { view.removeLayer(robotMarker); robotMarker = null; robotEl = null; }
      if (envelope) { view.removeLayer(envelope); envelope = null; }
    }

    const path = (nav?.path || []).map(([x, y]) => [y, x]);
    if (path.length > 1) {
      const brand = cssColor('--brand', '#0b6e7f');
      if (!pathLine) {
        pathLine = L.polyline(path, { color: brand, weight: 3, opacity: .9, interactive: false }).addTo(view);
      } else {
        pathLine.setLatLngs(path);
        pathLine.setStyle({ color: brand });
      }
    } else if (pathLine) {
      view.removeLayer(pathLine);
      pathLine = null;
    }

    if (nav?.target) {
      const [x, y] = nav.target;
      if (!targetMarker) {
        targetMarker = L.marker([y, x], {
          icon: L.divIcon({ className: 'target-icon', html: '<span class="target-pin"></span>', iconSize: [18, 18], iconAnchor: [9, 9] }),
          interactive: false,
          keyboard: false,
        }).addTo(view);
      } else {
        targetMarker.setLatLng([y, x]);
      }
    } else if (targetMarker) {
      view.removeLayer(targetMarker);
      targetMarker = null;
    }

    if (goal?.target) {
      const [x, y] = goal.target;
      if (!pendingMarker) {
        pendingMarker = L.marker([y, x], {
          icon: L.divIcon({ className: 'pending-icon', html: '<span class="pending-pin"></span>', iconSize: [18, 18], iconAnchor: [9, 9] }),
          interactive: false,
          keyboard: false,
        }).addTo(view);
      } else {
        pendingMarker.setLatLng([y, x]);
      }
    } else if (pendingMarker) {
      view.removeLayer(pendingMarker);
      pendingMarker = null;
    }
  }

  return {
    view,
    update,
    invalidate: () => {
      view.invalidateSize();
      if (!userMoved && boundsValue) view.fitBounds(boundsValue, { padding: [12, 12] });
    },
    refreshTheme: () => { imageKey = ''; },
  };
}
