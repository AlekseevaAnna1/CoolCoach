import cv2


class Camera:
    def __init__(self, index=0):
        self.cap = cv2.VideoCapture(index)

    def read(self):
        if not self.cap.isOpened():
            return None
        ok, frame = self.cap.read()
        return cv2.flip(frame, 1) if ok else None

    def close(self):
        self.cap.release()
        cv2.destroyAllWindows()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
