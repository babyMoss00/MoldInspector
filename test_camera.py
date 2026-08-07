from SciCam_class import *
import ctypes
import numpy as np
import cv2

# 枚举
devInfos = SCI_DEVICE_INFO_LIST()
nRet = SciCamera.SciCam_DiscoveryDevices(devInfos, SciCamTLType.SciCam_TLType_Gige)
print(f"枚举返回值: {nRet}, 设备数量: {devInfos.count}")

if devInfos.count > 0:
    info = devInfos.pDevInfo[0]
    ip_raw = info.info.gigeInfo.ip
    ip = f"{ip_raw & 0xFF}.{(ip_raw >> 8) & 0xFF}.{(ip_raw >> 16) & 0xFF}.{(ip_raw >> 24) & 0xFF}"
    print(f"相机IP: {ip}")

    # 创建并打开
    cam = SciCamera()
    print(f"创建设备: {cam.SciCam_CreateDevice(devInfos.pDevInfo[0])}")
    print(f"打开设备: {cam.SciCam_OpenDevice()}")

    # 连续模式
    xml = SciCamDeviceXmlType.SciCam_DeviceXml_Camera
    print(f"TriggerMode Off: {cam.SciCam_SetEnumValueByStringEx(xml, 'TriggerMode', 'Off')}")

    # 取流
    cam.SciCam_SetGrabTimeout(5000)
    cam.SciCam_ClearPayloadBuffer()
    print(f"开始取流: {cam.SciCam_StartGrabbing()}")

    # 取一帧
    ppayload = ctypes.c_void_p()
    nRet = cam.SciCam_Grab(ppayload)
    print(f"取图: {nRet}")

    if nRet == 0:
        print("取图成功！")
    else:
        print("取图失败")

    cam.SciCam_StopGrabbing()
    cam.SciCam_CloseDevice()
    cam.SciCam_DeleteDevice()
    print("测试完成")