@echo off
echo Enabling long paths...
reg add "HKLM\SYSTEM\CurrentControlSet\Control\FileSystem" /v "LongPathsEnabled" /t REG_DWORD /d 1 /f

echo Updating pip...
python -m pip install --upgrade pip

echo Installing required packages...
python -m pip install --upgrade setuptools wheel
python -m pip install --upgrade pyinstaller

echo Cleaning previous build files...
if exist "build" rd /s /q "build"
if exist "dist" rd /s /q "dist"
if exist "*.spec" del *.spec

echo Building standalone executable...
if exist "field_mappings.json" (
    python -m PyInstaller ^
        --clean ^
        --onefile ^
        --windowed ^
        --name db_migration_tool ^
        --add-data "field_mappings.json;." ^
        db_migration_tool.py
) else (
    python -m PyInstaller ^
        --clean ^
        --onefile ^
        --windowed ^
        --name db_migration_tool ^
        db_migration_tool.py
)

echo Build complete! You can find the executable in the dist folder.
if exist "dist\db_migration_tool.exe" (
    echo Build successful! The executable is in the dist folder.
) else (
    echo Build failed! Please check the error messages above.
)
pause
