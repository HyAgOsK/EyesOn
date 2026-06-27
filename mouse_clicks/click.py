# import the necessary packages
from imutils import face_utils
import numpy as np
import imutils
import dlib
import cv2
import time
from math import hypot
import threading

def midpoint(p1 ,p2):
    return int((p1.x + p2.x)/2), int((p1.y + p2.y)/2)

def get_blinking_ratio(eye_points, facial_landmarks):
    left_point = (facial_landmarks.part(eye_points[0]).x, facial_landmarks.part(eye_points[0]).y)
    right_point = (facial_landmarks.part(eye_points[3]).x, facial_landmarks.part(eye_points[3]).y)
    center_top = midpoint(facial_landmarks.part(eye_points[1]), facial_landmarks.part(eye_points[2]))
    center_bottom = midpoint(facial_landmarks.part(eye_points[5]), facial_landmarks.part(eye_points[4]))

    hor_line_length = hypot((left_point[0] - right_point[0]), (left_point[1] - right_point[1]))
    ver_line_length = hypot((center_top[0] - center_bottom[0]), (center_top[1] - center_bottom[1]))

    if ver_line_length == 0:
        return 0
    ratio = hor_line_length / ver_line_length
    return ratio

def get_blinking_ratio_np(eye_points, landmarks):
    left_point = landmarks[eye_points[0]]
    right_point = landmarks[eye_points[3]]
    center_top = ((landmarks[eye_points[1]] + landmarks[eye_points[2]]) / 2).astype(np.float32)
    center_bottom = ((landmarks[eye_points[5]] + landmarks[eye_points[4]]) / 2).astype(np.float32)

    hor_line_length = np.linalg.norm(left_point - right_point)
    ver_line_length = np.linalg.norm(center_top - center_bottom)
    if ver_line_length == 0:
        return 0
    return float(hor_line_length / ver_line_length)

def click_mouse_bbox(predictor, frame, bbox, padding=0.12):
    x1, y1, x2, y2 = bbox
    height, width = frame.shape[:2]
    pad_x = int((x2 - x1) * padding)
    pad_y = int((y2 - y1) * padding)
    x1 = max(0, x1 - pad_x)
    y1 = max(0, y1 - pad_y)
    x2 = min(width, x2 + pad_x)
    y2 = min(height, y2 + pad_y)

    crop = frame[y1:y2, x1:x2]
    if crop.size == 0:
        return 0

    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    rect = dlib.rectangle(0, 0, gray.shape[1] - 1, gray.shape[0] - 1)
    shape = predictor(gray, rect)
    landmarks = face_utils.shape_to_np(shape)
    return get_blinking_ratio_np([42, 43, 44, 45, 46, 47], landmarks)

def click_mouse(detector, predictor, frame):
    blinking_ratio = 0
    # resize the frame and convert it to grayscale
    frame = imutils.resize(frame, width=500)
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

    # detect faces in the grayscale image
    rects = detector(gray, 1)
    #print(rects)
    # loop over the face detections
    for (i, rect) in enumerate(rects):
        shape = predictor(gray, rect)
        t = predictor(gray, rect)
        shape = face_utils.shape_to_np(shape)

        det = shape[36:48]

        right_eye = get_blinking_ratio([36, 37, 38, 39, 40, 41], t)
        left_eye = get_blinking_ratio([42, 43, 44, 45, 46, 47], t)
        #blinking_ratio = (left_eye + right_eye) / 2
        blinking_ratio = left_eye
        #print(blinking_ratio)
    return blinking_ratio
