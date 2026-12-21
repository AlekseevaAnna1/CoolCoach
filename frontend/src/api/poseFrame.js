function finiteOrNull(value) {
  return Number.isFinite(value) ? value : null;
}

function pointFromJoint(joint) {
  if (!joint || !Number.isFinite(joint.x) || !Number.isFinite(joint.y)) {
    return null;
  }
  return {
    x: joint.x,
    y: joint.y,
    z: finiteOrNull(joint.z),
    visibility: finiteOrNull(joint.visibility),
    presence: finiteOrNull(joint.presence),
  };
}

export function pointsFromLandmarks(landmarks, names) {
  if (!landmarks) {
    return null;
  }
  const points = [];
  for (const name of names) {
    const point = pointFromJoint(landmarks[name]);
    if (!point) {
      return null;
    }
    points.push(point);
  }
  return points.length === names.length ? points : null;
}

// Пустой кадр сообщает серверу, что человека не видно.
// Кадр с точками без ширины и высоты сервер отклоняет, поэтому его не шлём.
export function liveFrameMessage(frame, names) {
  const points = pointsFromLandmarks(frame?.landmarks, names);
  if (!points) {
    return { points: [] };
  }

  const width = Number(frame?.imageWidth);
  const height = Number(frame?.imageHeight);
  if (!(width > 0) || !(height > 0)) {
    return null;
  }

  const message = { points, width, height };
  const worldPoints = pointsFromLandmarks(frame?.worldLandmarks, names);
  if (worldPoints) {
    message.world_points = worldPoints;
  }
  return message;
}
