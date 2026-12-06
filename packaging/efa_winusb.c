/* SPDX-License-Identifier: MIT
 * Install or stage WinUSB for the EFA Linker's two USB identities.
 */
#include <windows.h>
#include <objbase.h>
#include <shellapi.h>
#include <string.h>
#include <wchar.h>
#include "libwdi.h"

static int install_driver(unsigned short vid, unsigned short pid,
                          char *description, const char *inf, const char *directory,
                          struct wdi_device_info *devices)
{
    struct wdi_device_info target = {0};
    struct wdi_options_prepare_driver prepare = {0};
    struct wdi_options_install_driver install = {0};
    target.vid = vid;
    target.pid = pid;
    target.desc = description;
    prepare.driver_type = WDI_WINUSB;
    prepare.vendor_name = "EFA Linker Manager";
    install.pending_install_timeout = 60000;

    for (struct wdi_device_info *device = devices; device; device = device->next) {
        if (device->vid == vid && device->pid == pid && !device->is_composite) {
            if (device->driver && !_stricmp(device->driver, "WinUSB"))
                return WDI_SUCCESS;
            target.hardware_id = device->hardware_id;
            target.device_id = device->device_id;
            break;
        }
    }

    /* libwdi stages the driver for a device that has yet to enumerate. */
    int status = wdi_prepare_driver(&target, directory, inf, &prepare);
    if (status == WDI_SUCCESS)
        status = wdi_install_driver(&target, directory, inf, &install);
    return status;
}

static int install_drivers(struct wdi_device_info *devices)
{
    wchar_t directory[MAX_PATH + 1] = {0};
    GUID name;
    DWORD length = GetTempPathW(MAX_PATH, directory);
    if (!length || length + 39 > MAX_PATH || FAILED(CoCreateGuid(&name)) ||
            !StringFromGUID2(&name, directory + length, MAX_PATH - length) ||
            !CreateDirectoryW(directory, NULL))
        return WDI_ERROR_RESOURCE;

    char path[MAX_PATH * 4];
    int status = WDI_ERROR_RESOURCE;
    if (WideCharToMultiByte(CP_UTF8, 0, directory, -1, path, sizeof path, NULL, NULL)) {
        status = install_driver(0x0548, 0x1007, "EFA Linker", "efa-linker.inf", path, devices);
        if (status == WDI_SUCCESS)
            status = install_driver(0x04b4, 0x6473, "EFA Linker Startup", "efa-startup.inf", path, devices);
    }

    SHFILEOPSTRUCTW cleanup = {0};
    cleanup.wFunc = FO_DELETE;
    cleanup.pFrom = directory;
    cleanup.fFlags = FOF_SILENT | FOF_NOCONFIRMATION | FOF_NOERRORUI;
    SHFileOperationW(&cleanup);
    return status;
}

int main(int argc, char **argv)
{
    SetDefaultDllDirectories(LOAD_LIBRARY_SEARCH_SYSTEM32);
    if (argc == 2 && !strcmp(argv[1], "--self-test"))
        return wdi_is_driver_supported(WDI_WINUSB, NULL) ? 0 : 1;
    if (argc != 1)
        return WDI_ERROR_INVALID_PARAM;

    struct wdi_device_info *devices = NULL;
    struct wdi_options_create_list options = {0};
    options.list_all = TRUE;
    int status = wdi_create_list(&devices, &options);
    if (status != WDI_SUCCESS)
        return status;

    status = WDI_ERROR_NO_DEVICE;
    for (struct wdi_device_info *device = devices; device; device = device->next) {
        if (!device->is_composite && ((device->vid == 0x04b4 && device->pid == 0x6473) ||
                                     (device->vid == 0x0548 && device->pid == 0x1007))) {
            status = install_drivers(devices);
            break;
        }
    }
    wdi_destroy_list(devices);
    return status;
}
