"""Data models for VPS bandwidth tracking."""

from dataclasses import dataclass
from datetime import datetime
from typing import Optional
from sqlalchemy import create_engine, Column, Integer, String, Float, DateTime, Text
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker

Base = declarative_base()


@dataclass
class BandwidthData:
    """Standardized bandwidth data structure returned by collectors."""
    
    hostname: str
    vendor: str
    used_gb: float
    limit_gb: float
    percent: float
    in_gb: Optional[float] = None
    out_gb: Optional[float] = None
    ip_address: Optional[str] = None
    status: str = "success"
    error: Optional[str] = None
    timestamp: datetime = None
    reset_date: Optional[str] = None
    
    def __post_init__(self):
        """Set default timestamp if not provided."""
        if self.timestamp is None:
            self.timestamp = datetime.utcnow()
    
    def to_dict(self):
        """Convert to dictionary for JSON serialization."""
        return {
            'hostname': self.hostname,
            'vendor': self.vendor,
            'ip_address': self.ip_address,
            'bandwidth': {
                'used_gb': round(self.used_gb, 2),
                'limit_gb': round(self.limit_gb, 2),
                'percent': round(self.percent, 2),
                'in_gb': round(self.in_gb, 2) if self.in_gb is not None else None,
                'out_gb': round(self.out_gb, 2) if self.out_gb is not None else None,
            },
            'status': self.status,
            'error': self.error,
            'reset_date': self.reset_date,
            'last_updated': self.timestamp.isoformat() if self.timestamp else None,
        }


class BandwidthRecord(Base):
    """SQLAlchemy model for bandwidth usage records."""
    
    __tablename__ = 'bandwidth_records'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    hostname = Column(String(255), nullable=False, index=True)
    vendor = Column(String(50), nullable=False)
    ip_address = Column(String(50), nullable=True)
    
    # Bandwidth data
    used_gb = Column(Float, nullable=False)
    limit_gb = Column(Float, nullable=False)
    percent = Column(Float, nullable=False)
    in_gb = Column(Float, nullable=True)
    out_gb = Column(Float, nullable=True)
    reset_date = Column(String(50), nullable=True)
    
    # Status and error tracking
    status = Column(String(20), nullable=False, default='success')
    error_message = Column(Text, nullable=True)
    
    # Timestamps
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)
    
    def __repr__(self):
        """String representation."""
        return (
            f"<BandwidthRecord(hostname={self.hostname}, "
            f"vendor={self.vendor}, "
            f"used={self.used_gb:.2f}GB/{self.limit_gb:.2f}GB, "
            f"created_at={self.created_at})>"
        )
    
    def to_dict(self):
        """Convert to dictionary."""
        return {
            'id': self.id,
            'hostname': self.hostname,
            'vendor': self.vendor,
            'ip_address': self.ip_address,
            'bandwidth': {
                'used_gb': round(self.used_gb, 2),
                'limit_gb': round(self.limit_gb, 2),
                'percent': round(self.percent, 2),
                'in_gb': round(self.in_gb, 2) if self.in_gb is not None else None,
                'out_gb': round(self.out_gb, 2) if self.out_gb is not None else None,
            },
            'status': self.status,
            'error': self.error_message,
            'reset_date': self.reset_date,
            'timestamp': self.created_at.isoformat() if self.created_at else None,
        }
    
    @classmethod
    def from_bandwidth_data(cls, data: BandwidthData, ip_address: Optional[str] = None):
        """Create BandwidthRecord from BandwidthData.
        
        Args:
            data: BandwidthData instance
            ip_address: Optional IP address
            
        Returns:
            BandwidthRecord instance
        """
        return cls(
            hostname=data.hostname,
            vendor=data.vendor,
            ip_address=ip_address,
            used_gb=data.used_gb,
            limit_gb=data.limit_gb,
            percent=data.percent,
            in_gb=data.in_gb,
            out_gb=data.out_gb,
            reset_date=data.reset_date,
            status=data.status,
            error_message=data.error,
            created_at=data.timestamp or datetime.utcnow(),
        )
