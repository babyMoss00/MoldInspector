pyinstaller --noconfirm --onedir --windowed ^
  --name "MoldInspector" ^
  --add-data "Win64_x64;Win64_x64" ^
  --add-data "inspector_config.json;." ^
  --add-data "inspection_images;inspection_images" ^
  --add-data "SciCam_class.py;." ^
  --add-data "SciCamErrorDefine_const.py;." ^
  --add-data "SciCamInfo_header.py;." ^
  --add-data "SciCamPayload_header.py;." ^
  --hidden-import "numpy" ^
  --hidden-import "cv2" ^
  --hidden-import "json" ^
  --hidden-import "ctypes" ^
  app.py
pause