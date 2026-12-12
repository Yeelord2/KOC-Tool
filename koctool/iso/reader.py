import os
import struct
import time
from datetime import datetime
from typing import Optional, List, Tuple, Dict

class ISOFile:
    """Represents a file entry in the ISO filesystem"""
    def __init__(self, name: str, size: int, location: int, is_directory: bool = False, timestamp=None):
        self.name = name
        self.size = size
        self.location = location
        self.is_directory = is_directory
        self.timestamp = timestamp  # Store the file's timestamp
        self.children = []
        self.parent = None


class PS2ISOReader:
    """Handles reading PS2 ISO files using ISO 9660 filesystem"""
    
    SECTOR_SIZE = 2048
    
    # Allowed games - King of Colosseum series only
    ALLOWED_GAMES = {
        'SLPM_656.02': 'King of Colosseum II',
        'SLPM_652.06': 'King of Colosseum (Green) - Zero-One Disc',
        'SLPM_651.76': 'King of Colosseum (Red) - Shin Nippon x Zen Nippon x Pancrase Disc'
    }
    
    def __init__(self, iso_path: str):
        self.iso_path = iso_path
        self.file_handle = None
        self.root_directory = None
        self.game_name = None
        
    def open(self):
        """Open the ISO file and read the filesystem"""
        try:
            self.file_handle = open(self.iso_path, 'rb')
            self._read_primary_volume_descriptor()
            self._extract_game_name()
            
            # Validate that this is an allowed game
            if self.game_name not in self.ALLOWED_GAMES:
                raise Exception(f"This tool only supports King of Colosseum games.\nDetected game: {self.game_name or 'Unknown'}")
            
            return True
        except Exception as e:
            if self.file_handle:
                self.file_handle.close()
                self.file_handle = None
            raise
    
    def close(self):
        """Close the ISO file"""
        if self.file_handle:
            self.file_handle.close()
            self.file_handle = None
    
    def _read_primary_volume_descriptor(self):
        """Read the Primary Volume Descriptor to find the root directory"""
        # ISO 9660 Primary Volume Descriptor is at sector 16
        self.file_handle.seek(16 * self.SECTOR_SIZE)
        pvd = self.file_handle.read(self.SECTOR_SIZE)
        
        # Check if this is a valid PVD
        if pvd[0:1] != b'\x01' or pvd[1:6] != b'CD001':
            raise Exception("Invalid ISO 9660 filesystem")
        
        # Root directory record starts at byte 156
        root_record = pvd[156:156+34]
        
        # Parse root directory entry
        record_length = root_record[0]
        extent_location = struct.unpack('<I', root_record[2:6])[0]
        data_length = struct.unpack('<I', root_record[10:14])[0]
        
        # Read root directory
        self.root_directory = self._read_directory(extent_location, data_length, "/")
        self.root_directory.size = data_length
    
    def _parse_iso_datetime(self, date_bytes: bytes) -> Optional[datetime]:
        """Parse ISO 9660 date/time format (7 bytes)"""
        try:
            year = date_bytes[0] + 1900
            month = date_bytes[1]
            day = date_bytes[2]
            hour = date_bytes[3]
            minute = date_bytes[4]
            second = date_bytes[5]
            # date_bytes[6] is timezone offset in 15-minute intervals
            
            # Validate date components
            if month < 1 or month > 12 or day < 1 or day > 31:
                return None
            if hour > 23 or minute > 59 or second > 59:
                return None
                
            return datetime(year, month, day, hour, minute, second)
        except (ValueError, IndexError):
            return None
    
    def _read_directory(self, extent: int, length: int, path: str) -> ISOFile:
        """Read a directory and its contents"""
        self.file_handle.seek(extent * self.SECTOR_SIZE)
        data = self.file_handle.read(length)
        
        directory = ISOFile(path, 0, extent, is_directory=True)
        offset = 0
        
        while offset < length:
            if offset >= len(data):
                break
                
            record_length = data[offset]
            if record_length == 0:
                # Skip to next sector
                offset = ((offset // self.SECTOR_SIZE) + 1) * self.SECTOR_SIZE
                continue
            
            if offset + record_length > len(data):
                break
            
            record = data[offset:offset + record_length]
            
            # Parse directory record
            extent_location = struct.unpack('<I', record[2:6])[0]
            data_length = struct.unpack('<I', record[10:14])[0]
            flags = record[25]
            name_length = record[32]
            
            # Extract timestamp (7 bytes starting at offset 18)
            timestamp = None
            if len(record) >= 25:
                date_bytes = record[18:25]
                timestamp = self._parse_iso_datetime(date_bytes)
            
            if name_length > 0 and offset + 33 + name_length <= len(data):
                name = record[33:33 + name_length].decode('ascii', errors='ignore')
                
                # Skip '.' and '..' entries
                if name in ['\x00', '\x01']:
                    offset += record_length
                    continue
                
                # Clean up the name (remove version suffix)
                if ';' in name:
                    name = name.split(';')[0]
                
                is_dir = bool(flags & 0x02)
                
                file_entry = ISOFile(name, data_length, extent_location, is_dir, timestamp)
                file_entry.parent = directory
                directory.children.append(file_entry)
                
                # Recursively read subdirectories
                if is_dir and data_length > 0:
                    subdir = self._read_directory(extent_location, data_length, 
                                                  f"{path}{name}/")
                    file_entry.children = subdir.children
                    for child in file_entry.children:
                        child.parent = file_entry
            
            offset += record_length
        
        return directory
    
    def extract_file(self, file_entry: ISOFile, output_path: str):
        if file_entry.is_directory:
            os.makedirs(output_path, exist_ok=True)
        else:
            os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
            with open(self.iso_path, 'rb') as source, open(output_path, 'wb') as target:
                source.seek(file_entry.location * self.SECTOR_SIZE)
                remaining = file_entry.size
                while remaining:
                    chunk = source.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise OSError(f'Truncated ISO file: {file_entry.name}')
                    target.write(chunk)
                    remaining -= len(chunk)
        if file_entry.timestamp:
            self._set_file_timestamp(output_path, file_entry.timestamp)
    

    def extract_file_to_memory(self, file_entry: ISOFile) -> bytes:
        if file_entry.is_directory:
            return b''
        # Each operation owns its seek position; concurrent previews cannot race.
        with open(self.iso_path, 'rb') as handle:
            handle.seek(file_entry.location * self.SECTOR_SIZE)
            data = handle.read(file_entry.size)
        if len(data) != file_entry.size:
            raise OSError(f'Truncated ISO file: {file_entry.name}')
        return data

    def _set_file_timestamp(self, file_path: str, timestamp: datetime):
        """Set the modification and access time of a file"""
        try:
            # Convert datetime to timestamp
            mod_time = time.mktime(timestamp.timetuple())
            # Set both access time and modification time
            os.utime(file_path, (mod_time, mod_time))
        except Exception:
            # Silently ignore timestamp errors
            pass
    
    def get_file_tree(self) -> ISOFile:
        """Get the root directory tree"""
        return self.root_directory
    
    def _extract_game_name(self):
        """Extract the game's internal name from SYSTEM.CNF"""
        try:
            # Find SYSTEM.CNF in root directory
            if not self.root_directory:
                return
            
            system_cnf = None
            for child in self.root_directory.children:
                if child.name.upper() == 'SYSTEM.CNF':
                    system_cnf = child
                    break
            
            if not system_cnf or system_cnf.is_directory:
                return
            
            # Read SYSTEM.CNF content
            self.file_handle.seek(system_cnf.location * self.SECTOR_SIZE)
            data = self.file_handle.read(system_cnf.size)
            content = data.decode('ascii', errors='ignore')
            
            # Parse BOOT2 line to get game ID
            for line in content.split('\n'):
                line = line.strip()
                if line.startswith('BOOT2'):
                    # Format is usually: BOOT2 = cdrom0:\SLUS_123.45;1
                    parts = line.split('=')
                    if len(parts) >= 2:
                        boot_path = parts[1].strip()
                        # Extract game ID (e.g., SLUS_123.45)
                        if '\\' in boot_path:
                            game_id = boot_path.split('\\')[-1]
                            # Remove ;1 version suffix
                            if ';' in game_id:
                                game_id = game_id.split(';')[0]
                            self.game_name = game_id
                            return
            
            # If BOOT2 not found, try BOOT
            for line in content.split('\n'):
                line = line.strip()
                if line.startswith('BOOT'):
                    parts = line.split('=')
                    if len(parts) >= 2:
                        boot_path = parts[1].strip()
                        if '\\' in boot_path:
                            game_id = boot_path.split('\\')[-1]
                            if ';' in game_id:
                                game_id = game_id.split(';')[0]
                            self.game_name = game_id
                            return
                            
        except Exception:
            # Silently fail if we can't extract game name
            pass
    
    def get_game_name(self) -> Optional[str]:
        """Get the game's internal name"""
        return self.game_name
    
    def get_game_title(self) -> Optional[str]:
        """Get the game's full title from hardcoded list"""
        if not self.game_name:
            return None
        
        # Return hardcoded game title
        return self.ALLOWED_GAMES.get(self.game_name)


