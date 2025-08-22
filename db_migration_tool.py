#!/usr/bin/env python3
"""
Enhanced Database Migration Tool for El-Magicano System with GUI
Features:
- Graphical user interface for easy file selection
- Automatic schema detection and migration
- Data validation and cleaning
- Backup and rollback support
- Progress tracking and reporting
- Custom field mappings
- Dry run mode
"""

import os
import sys
import sqlite3
import json
import shutil
import logging
import tkinter as tk
from tkinter import ttk
from tkinter import filedialog
from tkinter import messagebox
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Any

# Configure logging with UTF-8 encoding
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('migration.log', encoding='utf-8'),
        logging.StreamHandler(sys.stdout)
    ]
)

# Replace unicode symbols with ASCII alternatives
SUCCESS_MARK = '[OK]'
ERROR_MARK = '[ERROR]'

class DatabaseMigrator:
    def __init__(self, source_db: str = None, target_db: str = "instance/school_system.db"):
        self.source_db = source_db
        self.target_db = target_db
        self.backup_path = None
        self.field_mappings = {}
        self.transformations = {}
        self.errors = []
        self.stats = {
            "tables_migrated": 0,
            "records_processed": 0,
            "records_succeeded": 0,
            "records_failed": 0
        }

    def load_field_mappings(self, mapping_file: str = "field_mappings.json") -> bool:
        """Load custom field mappings from JSON file"""
        try:
            if os.path.exists(mapping_file):
                with open(mapping_file, 'r', encoding='utf-8') as f:
                    self.field_mappings = json.load(f)
                logging.info(f"{SUCCESS_MARK} Loaded field mappings from {mapping_file}")
                return True
            return False
        except Exception as e:
            logging.error(f"{ERROR_MARK} Error loading field mappings: {e}")
            return False

    def create_backup(self) -> bool:
        """Create timestamped backup of target database"""
        if not os.path.exists(self.target_db):
            logging.info("No existing database to backup")
            return True

        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        backup_dir = 'backup_dbs'
        os.makedirs(backup_dir, exist_ok=True)
        self.backup_path = os.path.join(backup_dir, f"db_backup_{timestamp}.db")

        try:
            shutil.copy2(self.target_db, self.backup_path)
            logging.info(f"{SUCCESS_MARK} Created backup at: {self.backup_path}")
            return True
        except Exception as e:
            logging.error(f"{ERROR_MARK} Backup failed: {e}")
            return False

    def get_schema_info(self, db_path: str) -> Dict[str, List[Dict]]:
        """Extract schema information from database"""
        try:
            conn = sqlite3.connect(db_path)
            cursor = conn.cursor()
            
            schema = {}
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
            tables = cursor.fetchall()
            
            for table in tables:
                table_name = table[0]
                if table_name.startswith('sqlite_'):
                    continue
                    
                cursor.execute(f"PRAGMA table_info({table_name})")
                columns = cursor.fetchall()
                schema[table_name] = [
                    {
                        "name": col[1],
                        "type": col[2],
                        "notnull": col[3],
                        "dflt_value": col[4],
                        "pk": col[5]
                    }
                    for col in columns
                ]
            
            conn.close()
            return schema
        except Exception as e:
            logging.error(f"❌ Error getting schema info: {e}")
            return {}

    def validate_data(self, table: str, data: Dict) -> Tuple[bool, str]:
        """Validate data against schema requirements"""
        schema = self.get_schema_info(self.target_db).get(table, [])
        
        for column in schema:
            if column["notnull"] and column["name"] in data:
                if data[column["name"]] is None:
                    return False, f"NULL value in non-null column {column['name']}"
                
        return True, "Valid"

    def transform_data(self, table: str, data: Dict) -> Dict:
        """Apply any configured data transformations"""
        transformed = data.copy()
        
        # Apply field mappings if they exist
        mappings = self.field_mappings.get(table, {})
        for old_field, new_field in mappings.items():
            if old_field in transformed:
                transformed[new_field] = transformed.pop(old_field)
                
        # Apply custom transformations
        if table in self.transformations:
            for field, transform_func in self.transformations[table].items():
                if field in transformed:
                    transformed[field] = transform_func(transformed[field])
                    
        return transformed

    def migrate_table(self, source_conn: sqlite3.Connection, target_conn: sqlite3.Connection, 
                     table: str, batch_size: int = 1000) -> bool:
        """Migrate data from one table to another with batching support"""
        try:
            source_cursor = source_conn.cursor()
            target_cursor = target_conn.cursor()
            
            # Clear existing data from target table to avoid conflicts
            target_cursor.execute(f"DELETE FROM {table}")
            target_conn.commit()
            
            # Get column information
            source_cursor.execute(f"PRAGMA table_info({table})")
            columns = [col[1] for col in source_cursor.fetchall()]
            
            # Check if sqlite_sequence exists and reset if it does
            target_cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='sqlite_sequence'")
            if target_cursor.fetchone():
                target_cursor.execute(f"DELETE FROM sqlite_sequence WHERE name='{table}'")
                target_conn.commit()
            
            # Prepare batch processing
            source_cursor.execute(f"SELECT * FROM {table}")
            batch = []
            total_processed = 0
            
            while True:
                rows = source_cursor.fetchmany(batch_size)
                if not rows:
                    break
                    
                for row in rows:
                    data = dict(zip(columns, row))
                    transformed_data = self.transform_data(table, data)
                    is_valid, error = self.validate_data(table, transformed_data)
                    
                    if is_valid:
                        placeholders = ','.join(['?' for _ in transformed_data])
                        columns_str = ','.join(transformed_data.keys())
                        query = f"INSERT INTO {table} ({columns_str}) VALUES ({placeholders})"
                        batch.append(list(transformed_data.values()))
                    else:
                        self.errors.append(f"Invalid data in {table}: {error}")
                        self.stats["records_failed"] += 1
                
                if batch:
                    target_cursor.executemany(
                        f"INSERT INTO {table} ({columns_str}) VALUES ({placeholders})",
                        batch
                    )
                    total_processed += len(batch)
                    batch = []
                    
            target_conn.commit()
            self.stats["records_processed"] += total_processed
            self.stats["records_succeeded"] += total_processed
            self.stats["tables_migrated"] += 1
            logging.info(f"{SUCCESS_MARK} Migrated {total_processed} records from {table}")
            return True
            
        except Exception as e:
            logging.error(f"{ERROR_MARK} Error migrating table {table}: {e}")
            return False

    def migrate_database(self, dry_run: bool = False) -> bool:
        """Main migration process"""
        try:
            if not self.source_db:
                logging.error("❌ Source database not specified")
                return False

            # Create backup first
            if not dry_run and not self.create_backup():
                return False

            # Connect to databases
            source_conn = sqlite3.connect(self.source_db)
            target_conn = sqlite3.connect(self.target_db)

            # Get schema information
            source_schema = self.get_schema_info(self.source_db)
            target_schema = self.get_schema_info(self.target_db)

            if dry_run:
                logging.info("=== DRY RUN - No changes will be made ===")
                for table in source_schema:
                    if table in target_schema:
                        logging.info(f"Would migrate table: {table}")
                    else:
                        logging.warning(f"Table {table} not found in target schema")
                return True

            # Perform migration
            for table in source_schema:
                if table in target_schema:
                    if not self.migrate_table(source_conn, target_conn, table):
                        if self.backup_path:
                            self.rollback()
                        return False

            # Clean up
            source_conn.close()
            target_conn.close()

            self.print_summary()
            return True

        except Exception as e:
            logging.error(f"❌ Migration failed: {e}")
            if self.backup_path:
                self.rollback()
            return False

    def rollback(self) -> bool:
        """Restore from backup if something goes wrong"""
        if not self.backup_path or not os.path.exists(self.backup_path):
            logging.error("❌ No backup available for rollback")
            return False

        try:
            shutil.copy2(self.backup_path, self.target_db)
            logging.info(f"{SUCCESS_MARK} Rolled back to backup: {self.backup_path}")
            return True
        except Exception as e:
            logging.error(f"{ERROR_MARK} Rollback failed: {e}")
            return False

    def print_summary(self):
        """Print migration summary"""
        logging.info("\n=== Migration Summary ===")
        logging.info(f"Tables Migrated: {self.stats['tables_migrated']}")
        logging.info(f"Records Processed: {self.stats['records_processed']}")
        logging.info(f"Success: {self.stats['records_succeeded']}")
        logging.info(f"Failed: {self.stats['records_failed']}")
        
        if self.errors:
            logging.info("\nErrors encountered:")
            for error in self.errors:
                logging.error(error)

class MigrationApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Database Migration Tool")
        self.root.geometry("600x400")
        
        # Variables
        self.source_path = tk.StringVar()
        self.target_path = tk.StringVar(value="instance/school_system.db")
        self.mappings_path = tk.StringVar()
        self.dry_run = tk.BooleanVar()
        self.progress_var = tk.DoubleVar()
        
        # Configure grid
        self.root.grid_columnconfigure(1, weight=1)
        
        # Create GUI elements
        self.create_widgets()
        
        # Style
        style = ttk.Style()
        style.configure("Migration.TButton", padding=5)
        
    def create_widgets(self):
        # Source file selection
        ttk.Label(self.root, text="Source Database:").grid(row=0, column=0, padx=5, pady=5, sticky="e")
        ttk.Entry(self.root, textvariable=self.source_path).grid(row=0, column=1, padx=5, pady=5, sticky="ew")
        ttk.Button(self.root, text="Browse", command=lambda: self.browse_file(self.source_path), style="Migration.TButton").grid(row=0, column=2, padx=5, pady=5)
        
        # Target file selection
        ttk.Label(self.root, text="Target Database:").grid(row=1, column=0, padx=5, pady=5, sticky="e")
        ttk.Entry(self.root, textvariable=self.target_path).grid(row=1, column=1, padx=5, pady=5, sticky="ew")
        ttk.Button(self.root, text="Browse", command=lambda: self.browse_file(self.target_path), style="Migration.TButton").grid(row=1, column=2, padx=5, pady=5)
        
        # Mappings file selection
        ttk.Label(self.root, text="Mappings File:").grid(row=2, column=0, padx=5, pady=5, sticky="e")
        ttk.Entry(self.root, textvariable=self.mappings_path).grid(row=2, column=1, padx=5, pady=5, sticky="ew")
        ttk.Button(self.root, text="Browse", command=lambda: self.browse_file(self.mappings_path, [("JSON files", "*.json")]), style="Migration.TButton").grid(row=2, column=2, padx=5, pady=5)
        
        # Dry run checkbox
        ttk.Checkbutton(self.root, text="Dry Run (Preview only)", variable=self.dry_run).grid(row=3, column=1, padx=5, pady=5, sticky="w")
        
        # Progress bar
        self.progress = ttk.Progressbar(self.root, variable=self.progress_var, maximum=100)
        self.progress.grid(row=4, column=0, columnspan=3, padx=5, pady=10, sticky="ew")
        
        # Status label
        self.status_label = ttk.Label(self.root, text="Ready", anchor="center")
        self.status_label.grid(row=5, column=0, columnspan=3, padx=5, pady=5)
        
        # Log text area
        self.log_text = tk.Text(self.root, height=10, wrap=tk.WORD)
        self.log_text.grid(row=6, column=0, columnspan=3, padx=5, pady=5, sticky="nsew")
        
        # Scrollbar for log
        scrollbar = ttk.Scrollbar(self.root, command=self.log_text.yview)
        scrollbar.grid(row=6, column=3, sticky="ns")
        self.log_text.configure(yscrollcommand=scrollbar.set)
        
        # Control buttons
        button_frame = ttk.Frame(self.root)
        button_frame.grid(row=7, column=0, columnspan=3, pady=10)
        
        ttk.Button(button_frame, text="Start Migration", command=self.start_migration, style="Migration.TButton").pack(side=tk.LEFT, padx=5)
        ttk.Button(button_frame, text="Clear Log", command=self.clear_log, style="Migration.TButton").pack(side=tk.LEFT, padx=5)
        
        # Configure grid weights
        self.root.grid_rowconfigure(6, weight=1)
        
    def browse_file(self, path_var, filetypes=[("Database files", "*.db"), ("All files", "*.*")]):
        filename = filedialog.askopenfilename(filetypes=filetypes)
        if filename:
            path_var.set(filename)
            
    def log_message(self, message):
        self.log_text.insert(tk.END, f"{message}\n")
        self.log_text.see(tk.END)
        self.root.update()
        
    def clear_log(self):
        self.log_text.delete(1.0, tk.END)
        
    def update_status(self, message):
        self.status_label.config(text=message)
        self.root.update()
        
    def start_migration(self):
        if not self.source_path.get():
            messagebox.showerror("Error", "Please select a source database file")
            return
            
        if not self.target_path.get():
            messagebox.showerror("Error", "Please select a target database file")
            return
            
        # Create custom logging handler to redirect to GUI
        class GUIHandler(logging.Handler):
            def __init__(self, callback):
                super().__init__()
                self.callback = callback
                
            def emit(self, record):
                msg = self.format(record)
                self.callback(msg)
        
        # Configure logging to GUI
        logger = logging.getLogger()
        gui_handler = GUIHandler(self.log_message)
        gui_handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
        logger.addHandler(gui_handler)
        
        try:
            self.clear_log()
            self.update_status("Starting migration...")
            self.progress_var.set(0)
            
            migrator = DatabaseMigrator(self.source_path.get(), self.target_path.get())
            
            if self.mappings_path.get():
                migrator.load_field_mappings(self.mappings_path.get())
                
            success = migrator.migrate_database(dry_run=self.dry_run.get())
            
            if success:
                self.progress_var.set(100)
                status = "Migration completed successfully!"
                icon = "info"
            else:
                status = "Migration failed. Check the log for details."
                icon = "error"
                
            self.update_status(status)
            messagebox.showinfo("Migration Complete", status) if icon == "info" else messagebox.showerror("Migration Failed", status)
            
        except Exception as e:
            self.log_message(f"Error: {str(e)}")
            messagebox.showerror("Error", f"An error occurred: {str(e)}")
            self.update_status("Migration failed")
            
        finally:
            # Remove GUI handler
            logger.removeHandler(gui_handler)

def main():
    root = tk.Tk()
    app = MigrationApp(root)
    root.mainloop()

if __name__ == '__main__':
    main()
