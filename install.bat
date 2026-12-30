@echo off
setlocal EnableExtensions
set "ROOT=%~dp0"
cd /d "%ROOT%"
set "REQ=requirements.txt"

echo =====================================================
echo  ComfyUI Polaris - dependency installer
echo =====================================================
echo.

if not exist "%REQ%" (
    echo ERROR: %REQ% not found next to install.bat.
    exit /b 1
)

rem ---- pick a Python 3.10-3.12 interpreter ----
set "PYEXE="
where py >nul 2>nul
if not errorlevel 1 (
    py -3.12 -c "pass" >nul 2>nul
    if not errorlevel 1 set "PYEXE=py -3.12"
)
if not defined PYEXE (
    python -c "import sys; sys.exit(0 if (3, 10) <= sys.version_info[0:2] < (3, 13) else 1)" >nul 2>nul
    if not errorlevel 1 set "PYEXE=python"
)
if not defined PYEXE (
    echo ERROR: Python 3.10-3.12 not found.
    echo Install Python 3.12 from https://www.python.org/downloads/ and re-run.
    exit /b 1
)
echo Using interpreter: %PYEXE%
echo.

echo [0/5] Folder structure
rem ---- runtime folders (a fresh clone ships none) ----
for %%D in (input output user temp custom_nodes blueprints) do if not exist "%%D" mkdir "%%D"
for %%D in (audio_encoders background_removal checkpoints clip clip_vision configs controlnet detection diffusers diffusion_models embeddings frame_interpolation geometry_estimation gligen hypernetworks latent_upscale_models loras model_patches optical_flow photomaker style_models text_encoders unet upscale_models vae vae_approx) do if not exist "models\%%D" mkdir "models\%%D"
rem ---- placeholder files (keep the folders visible in the UI) ----
for %%F in (
    "blueprints\put_blueprints_here"
    "models\audio_encoders\put_audio_encoder_models_here"
    "models\background_removal\put_background_removal_models_here"
    "models\checkpoints\put_checkpoints_here"
    "models\clip\put_clip_or_text_encoder_models_here"
    "models\clip_vision\put_clip_vision_models_here"
    "models\controlnet\put_controlnets_and_t2i_here"
    "models\detection\put_detection_models_here"
    "models\diffusers\put_diffusers_models_here"
    "models\diffusion_models\put_diffusion_model_files_here"
    "models\embeddings\put_embeddings_or_textual_inversion_concepts_here"
    "models\frame_interpolation\put_frame_interpolation_models_here"
    "models\geometry_estimation\put_geometry_estimation_models_here"
    "models\gligen\put_gligen_models_here"
    "models\hypernetworks\put_hypernetworks_here"
    "models\latent_upscale_models\put_latent_upscale_models_here"
    "models\loras\put_loras_here"
    "models\model_patches\put_model_patches_here"
    "models\optical_flow\put_optical_flow_models_here"
    "models\photomaker\put_photomaker_models_here"
    "models\style_models\put_t2i_style_model_here"
    "models\text_encoders\put_text_encoder_files_here"
    "models\unet\put_unet_files_here"
    "models\upscale_models\put_esrgan_and_other_upscale_models_here"
    "models\vae\put_vae_here"
    "models\vae_approx\put_taesd_encoder_pth_and_taesd_decoder_pth_here"
    "output\_output_images_will_be_put_here"
) do if not exist "%%~F" type nul > "%%~F"
echo.

echo [1/5] DirectML venv (.venv) - primary Polaris backend
if not exist ".venv\Scripts\python.exe" (
    %PYEXE% -m venv .venv
    if errorlevel 1 ( echo ERROR: failed to create .venv & exit /b 1 )
)
call :extract DIRECTML "%TEMP%\req-directml.txt"
if errorlevel 1 ( echo ERROR: DIRECTML section missing in %REQ% & exit /b 1 )
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv\Scripts\python.exe" -m pip install --prefer-binary -r "%TEMP%\req-directml.txt"
if errorlevel 1 ( echo ERROR: DirectML dependencies failed to install. & exit /b 1 )
".venv\Scripts\python.exe" -m pip uninstall -y kernels >nul 2>nul
".venv\Scripts\python.exe" scripts\patch_venv_security.py ".venv"
if errorlevel 1 ( echo ERROR: Security patch failed for .venv & exit /b 1 )
echo.

echo [2/5] ComfyUI-Manager (.venv)
call :extract MANAGER "%TEMP%\req-manager.txt"
if not errorlevel 1 (
    ".venv\Scripts\python.exe" -m pip install --prefer-binary -r "%TEMP%\req-manager.txt"
)
echo.

echo [3/5] ZLUDA venv (.venv-zluda) - optional backend
if not exist ".venv-zluda\Scripts\python.exe" (
    %PYEXE% -m venv .venv-zluda
    if errorlevel 1 ( echo ERROR: failed to create .venv-zluda & exit /b 1 )
)
call :extract ZLUDA "%TEMP%\req-zluda.txt"
if errorlevel 1 ( echo ERROR: ZLUDA section missing in %REQ% & exit /b 1 )
".venv-zluda\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv-zluda\Scripts\python.exe" -m pip install --prefer-binary -r "%TEMP%\req-zluda.txt"
if errorlevel 1 ( echo ERROR: ZLUDA dependencies failed to install. & exit /b 1 )
".venv-zluda\Scripts\python.exe" -m pip uninstall -y kernels >nul 2>nul
".venv-zluda\Scripts\python.exe" scripts\patch_venv_security.py ".venv-zluda"
if errorlevel 1 ( echo ERROR: Security patch failed for .venv-zluda & exit /b 1 )
echo.

echo [4/5] ZLUDA runtime download + deploy
set "DL=%TEMP%\comfyui-polaris"
if not exist "%DL%" mkdir "%DL%"
set "ZL_ZIP=%DL%\zluda-3.9.6.zip"
set "ROCM_LIBS_7Z=%DL%\ROCmLibs.7z"

rem ---- ZLUDA CUDA shims (windows-rocm5, from lshqqytiger/ZLUDA releases) ----
if not exist "%ZL_ZIP%" (
    curl.exe --ssl-no-revoke -fLsS -o "%ZL_ZIP%" "https://github.com/lshqqytiger/ZLUDA/releases/download/rel.854c58e1565c3597e17046d7cc2b1eab96fcdf55/ZLUDA-windows-rocm5-amd64.zip" >nul 2>nul
    if errorlevel 1 if exist "%ZL_ZIP%" del /f /q "%ZL_ZIP%" >nul 2>nul
)
if not exist "%ZL_ZIP%" (
    echo     WARNING: ZLUDA download failed - shims NOT deployed.
) else (
    if exist ".venv-zluda\Lib\site-packages\torch\lib" (
        if not exist "%DL%\zluda\nvcuda.dll" (
            tar -xf "%ZL_ZIP%" -C "%DL%" >nul 2>nul
        )
        if exist "%DL%\zluda\nvcuda.dll" (
            copy /y "%DL%\zluda\nvcuda.dll"   ".venv-zluda\Lib\site-packages\torch\lib\nvcuda.dll"     >nul
            copy /y "%DL%\zluda\cublas.dll"   ".venv-zluda\Lib\site-packages\torch\lib\cublas64_11.dll" >nul
            copy /y "%DL%\zluda\cusparse.dll" ".venv-zluda\Lib\site-packages\torch\lib\cusparse64_11.dll" >nul
            copy /y "%DL%\zluda\nvrtc.dll"    ".venv-zluda\Lib\site-packages\torch\lib\nvrtc64_112_0.dll" >nul
            echo     ZLUDA shims deployed to .venv-zluda\torch\lib
        ) else (
            del /f /q "%ZL_ZIP%" >nul 2>nul
            echo     WARNING: ZLUDA extract failed - shims NOT deployed. Delete %DL%\zluda and re-run to retry.
        )
    ) else (
        echo     WARNING: .venv-zluda\torch\lib not found - ZLUDA shims NOT deployed.
    )
)

rem ---- ROCm/HIP runtime (local, project-only; no AMD installer) ----
set "HIP_LOCAL=%ROOT%hip"
if not exist "%HIP_LOCAL%\bin" mkdir "%HIP_LOCAL%\bin"

rem ROCm math libs from AMD package (download, extract, delete exe)
set "AMD_HIP_EXE_URL=https://download.amd.com/developer/eula/rocm-hub/AMD-Software-PRO-Edition-23.Q4-Win10-Win11-For-HIP.exe"
if not exist "%HIP_LOCAL%\bin\rocblas.dll" (
    if not defined AMD_HIP_EXE_URL (
        echo     WARNING: AMD_HIP_EXE_URL not set - cannot download AMD HIP package.
    ) else (
        echo     Downloading AMD HIP package...
        curl.exe --ssl-no-revoke -fLsS -o "%DL%\AMD-Software-PRO-Edition-23.Q4-Win10-Win11-For-HIP.exe" "%AMD_HIP_EXE_URL%" >nul 2>nul
        if errorlevel 1 if exist "%DL%\AMD-Software-PRO-Edition-23.Q4-Win10-Win11-For-HIP.exe" del /f /q "%DL%\AMD-Software-PRO-Edition-23.Q4-Win10-Win11-For-HIP.exe" >nul 2>nul
        if exist "%DL%\AMD-Software-PRO-Edition-23.Q4-Win10-Win11-For-HIP.exe" (
            echo     Extracting AMD HIP package...
            %PYEXE% scripts\extract_amd_hip.py "%DL%\AMD-Software-PRO-Edition-23.Q4-Win10-Win11-For-HIP.exe" "%DL%\amd-extracted" "Packages/Apps/ROCmSDKPackages/LibrariesRuntime/ROCm_Libs_RT.msi" "Packages/Drivers/Display/WT6A_INF/AMDOCL/amdhip64.dll" "Packages/Drivers/Display/WT6A_INF/AMDOCL/amd_comgr.dll" >nul 2>nul
            if exist "%DL%\amd-extracted\Packages\Drivers\Display\WT6A_INF\AMDOCL\amdhip64.dll" (
                copy /y "%DL%\amd-extracted\Packages\Drivers\Display\WT6A_INF\AMDOCL\amdhip64.dll" "%HIP_LOCAL%\bin\amdhip64.dll" >nul
                copy /y "%DL%\amd-extracted\Packages\Drivers\Display\WT6A_INF\AMDOCL\amd_comgr.dll" "%HIP_LOCAL%\bin\amd_comgr.dll" >nul
                echo     HIP runtime DLLs deployed to %HIP_LOCAL%\bin project-only
            ) else (
                echo     WARNING: AMD HIP package extract failed or layout changed.
            )
            if exist "%DL%\amd-extracted\Packages\Apps\ROCmSDKPackages\LibrariesRuntime\ROCm_Libs_RT.msi" (
                if not exist "%DL%\rocm-libs" mkdir "%DL%\rocm-libs"
                %PYEXE% scripts\extract_msi.py "%DL%\amd-extracted\Packages\Apps\ROCmSDKPackages\LibrariesRuntime\ROCm_Libs_RT.msi" "%DL%\rocm-libs" >nul 2>nul
                if errorlevel 1 echo     WARNING: ROCm libs extract failed.
                for /r "%DL%\rocm-libs" %%F in (rocblas.dll) do if exist "%%~fF" xcopy /e /y /q "%%~dpF*" "%HIP_LOCAL%\bin\" >nul 2>nul
                if exist "%HIP_LOCAL%\bin\rocblas.dll" (
                    echo     ROCm math libs deployed to %HIP_LOCAL%\bin project-only
                ) else (
                    echo     WARNING: ROCm math libs extract failed - rocblas.dll not deployed.
                )
            ) else (
                echo     WARNING: ROCm_Libs_RT.msi not found in AMD package.
            )
            del /f /q "%DL%\AMD-Software-PRO-Edition-23.Q4-Win10-Win11-For-HIP.exe" >nul 2>nul
            echo     Deleted AMD package exe.
        ) else (
            echo     WARNING: AMD HIP package download failed.
        )
    )
)

rem ---- gfx803 rocBLAS tensile libs (brknsoul ROCmLibs, HIP 5.7.1) ----
rem The AMD 23.Q4 ROCm SDK provides a HIP-5.7 rocblas.dll but no gfx803 Tensile
rem kernels. ROCmLibs.7z supplies TensileLibrary.dat + the gfx803 kernel files
rem that rocblas.dll loads; the archive contains no rocblas.dll itself.
if not exist "%HIP_LOCAL%\bin\library\TensileLibrary.dat" (
    if not exist "%ROCM_LIBS_7Z%" (
        curl.exe --ssl-no-revoke -fLsS -o "%ROCM_LIBS_7Z%" "https://github.com/brknsoul/ROCmLibs/raw/refs/heads/main/ROCmLibs.7z" >nul 2>nul
        if errorlevel 1 if exist "%ROCM_LIBS_7Z%" del /f /q "%ROCM_LIBS_7Z%" >nul 2>nul
    )
    if not exist "%ROCM_LIBS_7Z%" (
        echo     WARNING: ROCmLibs.7z download failed - gfx803 Tensile libs NOT deployed.
    ) else (
        %PYEXE% scripts\extract_amd_hip.py "%ROCM_LIBS_7Z%" "%HIP_LOCAL%\bin" library/TensileLibrary.dat library/TensileLibrary_gfx803.co library/Kernels.so-000-gfx803.hsaco library/TensileManifest.txt >nul 2>nul
        if exist "%ROCM_LIBS_7Z%" del /f /q "%ROCM_LIBS_7Z%" >nul 2>nul
        if exist "%HIP_LOCAL%\bin\library\TensileLibrary.dat" (
            echo     gfx803 Tensile libs deployed to %HIP_LOCAL%\bin\library
        ) else (
            echo     WARNING: ROCmLibs.7z extract failed - gfx803 Tensile libs NOT deployed.
        )
    )
) else (
    echo     gfx803 Tensile libs already present
)

rem ---- gfx803/gfx900 community rocBLAS pack (advanced-lvl-up, HIP SDK 5.7.1/6.2.4) ----
rem Matched community rocblas.dll + lazy Tensile kernels for Polaris/Vega.
rem Overwrites the AMD rocblas.dll and merges its library into hip\bin\library,
rem which rocblas searches before hip\bin\rocblas\library.
set "ALUP_7Z=%DL%\alup-gfx803.7z"
if not exist "%HIP_LOCAL%\bin\.alup_gfx803" (
    if not exist "%ALUP_7Z%" (
        curl.exe --ssl-no-revoke -fLsS -o "%ALUP_7Z%" "https://github.com/advanced-lvl-up/Rx470-Vega10-Rx580-gfx803-gfx900-fix-AMD-GPU/releases/download/v1.0.0/rocm.gfx800-gfx900-for.hip.sdk.5.7.1-and-6.2.4.7z" >nul 2>nul
        if errorlevel 1 if exist "%ALUP_7Z%" del /f /q "%ALUP_7Z%" >nul 2>nul
    )
    if exist "%ALUP_7Z%" (
        echo     Deploying community gfx803 rocBLAS pack...
        %PYEXE% scripts\extract_amd_hip.py "%ALUP_7Z%" "%DL%\rocm-alup" >nul 2>nul
        if exist "%DL%\rocm-alup\rocblas.dll" (
            if not exist "%HIP_LOCAL%\bin\library" mkdir "%HIP_LOCAL%\bin\library"
            copy /y "%DL%\rocm-alup\rocblas.dll" "%HIP_LOCAL%\bin\rocblas.dll" >nul
            xcopy /e /y /q "%DL%\rocm-alup\library\*" "%HIP_LOCAL%\bin\library\" >nul
            echo alup gfx803 rocBLAS> "%HIP_LOCAL%\bin\.alup_gfx803"
            echo     community gfx803 rocBLAS deployed - rocblas.dll + library overwritten
        ) else (
            echo     WARNING: alup gfx803 pack extract failed - AMD rocblas.dll left in place.
        )
        if exist "%ALUP_7Z%" del /f /q "%ALUP_7Z%" >nul 2>nul
    ) else (
        echo     WARNING: alup gfx803 pack download failed - AMD rocblas.dll left in place.
    )
) else (
    echo     community gfx803 rocBLAS pack already deployed
)

echo.

echo [5/5] Precompiling bytecode
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m compileall -q -j 0 comfy comfy_extras comfy_execution app api_server utils comfy_api >nul 2>nul
)
if exist ".venv-zluda\Scripts\python.exe" (
    ".venv-zluda\Scripts\python.exe" -m compileall -q -j 0 comfy comfy_extras comfy_execution app api_server utils comfy_api >nul 2>nul
)
echo.

echo =====================================================
echo  Done. Run ComfyUI:
echo    .venv\Scripts\python.exe main.py --directml 0 --cpu-vae
echo    python main.py --zluda    (relaunches into .venv-zluda)
echo =====================================================
exit /b 0

rem -------------------------------------------------------
rem  Extract the dependency lines of one marked section from
rem  requirements.txt into %2. Sections are delimited by
rem  lines matching:  # ==== SECTIONNAME ====
rem -------------------------------------------------------
:extract
set "SEC=%~1"
set "OUT=%~2"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$lines = Get-Content -LiteralPath 'requirements.txt' -Encoding UTF8; $on = $false; $out = @(); foreach ($s in $lines) { if ($s -match '^# ==== ') { $on = ($s -match '^# ==== %SEC% ====$'); continue }; if ($on -and $s -match '\S' -and $s -notmatch '^# *=+ *$') { $out += $s } }; if ($out.Count -eq 0) { exit 1 }; Set-Content -LiteralPath '%OUT%' -Value $out -Encoding UTF8"
exit /b %errorlevel%
